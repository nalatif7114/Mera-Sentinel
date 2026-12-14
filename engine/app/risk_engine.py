"""Treasury policy & macro-financial risk engine for Mera Sentinel."""

from __future__ import annotations

import os
import re
import time
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.telemetry import MerchantTelemetry, get_chain_config

MacroStance = Literal["hawkish", "dovish", "neutral"]
PolicyAction = Literal["RAISE_OPEX_CAP", "TIGHTEN_OPEX_CAP", "HOLD"]

# Lazy singleton cache for optional HuggingFace ProsusAI/finbert pipeline
_FINBERT_PIPELINE: Any = None
_FINBERT_LOAD_ATTEMPTED: bool = False

# Bilingual (Indonesian + English) deterministic macro-financial lexicon
HAWKISH_PATTERNS: list[tuple[str, float]] = [
    (r"\bhawkish\b", 1.4),
    (r"\brate\s+hik(e|es|ing)\b", 1.3),
    (r"\bhigher[\s-]+for[\s-]+longer\b", 1.3),
    (r"\bsticky\s+inflation\b", 1.2),
    (r"\bvolatility\s+spikes?\b", 1.1),
    (r"\bmenaikkan\s+suku\s+bunga\b", 1.4),
    (r"\bsuku\s+bunga\s+(naik|meningkat|tinggi|dikerek)\b", 1.4),
    (r"\bbi[\s-]?rate\s+(naik|meningkat|dikerek)\b", 1.5),
    (r"\bkenaikan\s+(suku\s+bunga|bi[\s-]?rate|ppn|pajak|tarif)\b", 1.3),
    (r"\btekanan\s+inflasi\b", 1.3),
    (r"\binflasi\s+(melonjak|naik|tinggi|memanas|meningkat)\b", 1.2),
    (r"\binflation\s+(surge|spike|hot|rising|sticky|accelerates)\b", 1.2),
    (r"\btighten(ing|s|ed)?\b", 1.1),
    (r"\bpengetatan\s+(moneter|likuiditas|kredit)\b", 1.3),
    (r"\bpelemahan\s+rupiah\b", 1.2),
    (r"\brupiah\s+(melemah|anjlok|tertekan|tembus)\b", 1.1),
    (r"\b(fed|fomc|bi)\s+.*(higher[\s-]+for[\s-]+longer|tahan\s+bunga\s+tinggi)\b", 1.2),
    (r"\b(recession|resesi|default|gagal\s+bayar|krisis|stagflasi|stagflation)\b", 1.1),
    (r"\bdaya\s+beli\s+(menurun|melemah|lesu|turun)\b", 1.0),
]

DOVISH_PATTERNS: list[tuple[str, float]] = [
    (r"\bdovish\b", 1.4),
    (r"\brate\s+cut(s|ting)?\b", 1.3),
    (r"\bcuts?\s+(benchmark\s+|interest\s+|policy\s+)?rates?\b", 1.4),
    (r"\bconsumption\s+surges?\b", 1.1),
    (r"\b(menurunkan|pangkas|memangkas)\s+(suku\s+bunga|bi[\s-]?rate)\b", 1.4),
    (r"\b(pemangkasan|penurunan)\s+(suku\s+bunga|bi[\s-]?rate)\b", 1.4),
    (r"\b(suku\s+bunga|bi[\s-]?rate)\s+(turun|dipangkas|diturunkan|melandai)\b", 1.4),
    (r"\binflasi\s+(melandai|turun|terkendali|jinak|stabil)\b", 1.2),
    (r"\binflation\s+(cools|eases|falls|moderates|declines)\b", 1.1),
    (r"\b(quantitative\s+easing|pelonggaran\s+moneter|likuiditas\s+longgar)\b", 1.3),
    (r"\b(stimulus|insentif|subsidi)\s+(umkm|ekonomi|fiskal|kredit|kur)\b", 1.3),
    (r"\brupiah\s+(menguat|stabil|perkasa)\b", 1.0),
    (r"\bdaya\s+beli\s+(menguat|pulih|meningkat|tumbuh)\b", 1.2),
    (r"\b(economic\s+rebound|pertumbuhan\s+ekonomi\s+kuat|ekspansi\s+umkm)\b", 1.0),
]


class MacroSentimentResult(BaseModel):
    headline: Optional[str] = None
    stance: MacroStance = "neutral"
    confidence: float = Field(ge=0.0, le=1.0, default=0.75)
    analyzer: Literal["finbert", "rule_based"] = "rule_based"
    signals: list[str] = Field(default_factory=list)


class RiskBreakdown(BaseModel):
    opexLiquidityRatio: float = Field(description="OpEx liquid balance / estimated daily UMKM volume")
    creditUtilizationRatio: float = Field(description="Active debt / credit limit on MerchantCreditLine")
    liquidityRiskPoints: int
    creditRiskPoints: int
    macroRiskAdjustment: int
    governanceRiskPoints: int


class Eip712TypedData(BaseModel):
    domain: dict[str, Any]
    types: dict[str, list[dict[str, str]]]
    primaryType: str = "TreasuryPolicyUpdate"
    message: dict[str, Any]


class TreasuryPolicyRecommendation(BaseModel):
    action: PolicyAction
    recommendedOpexCapIDR: int
    currentOpexCapIDR: int
    riskScore: int = Field(ge=0, le=100)
    rationale: str
    macroSentiment: MacroSentimentResult
    metrics: RiskBreakdown
    eip712TypedData: Eip712TypedData


def is_finbert_enabled() -> bool:
    """Check whether optional HuggingFace ProsusAI/finbert inference is explicitly enabled."""
    return os.getenv("ENABLE_FINBERT", "false").strip().lower() in {"1", "true", "yes"}


def _get_finbert_pipeline() -> Any:
    """Lazily initialize ProsusAI/finbert only when ENABLE_FINBERT=true (never during build/import)."""
    global _FINBERT_PIPELINE, _FINBERT_LOAD_ATTEMPTED
    if not is_finbert_enabled():
        return None
    if _FINBERT_LOAD_ATTEMPTED:
        return _FINBERT_PIPELINE

    _FINBERT_LOAD_ATTEMPTED = True
    try:
        from transformers import pipeline  # type: ignore

        local_only = os.getenv("FINBERT_LOCAL_ONLY", "false").strip().lower() in {"1", "true", "yes"}
        _FINBERT_PIPELINE = pipeline(
            "text-classification",
            model="ProsusAI/finbert",
            model_kwargs={"local_files_only": local_only},
        )
    except Exception:
        _FINBERT_PIPELINE = None
    return _FINBERT_PIPELINE


def _analyze_rule_based_macro(headline: str) -> MacroSentimentResult:
    """Fast deterministic financial macro sentiment classifier (ID + EN)."""
    text = (headline or "").strip()
    if not text:
        return MacroSentimentResult(
            headline=None,
            stance="neutral",
            confidence=0.85,
            analyzer="rule_based",
            signals=["no_macro_headline_supplied"],
        )

    lowered = text.lower()
    hawk_score = 0.0
    dove_score = 0.0
    matched_signals: list[str] = []

    for pattern, weight in HAWKISH_PATTERNS:
        match = re.search(pattern, lowered)
        if match:
            hawk_score += weight
            matched_signals.append(f"hawkish:{match.group(0)}")

    for pattern, weight in DOVISH_PATTERNS:
        match = re.search(pattern, lowered)
        if match:
            dove_score += weight
            matched_signals.append(f"dovish:{match.group(0)}")

    net = hawk_score - dove_score
    if abs(net) < 0.35:
        return MacroSentimentResult(
            headline=text,
            stance="neutral",
            confidence=0.72 if not matched_signals else 0.62,
            analyzer="rule_based",
            signals=matched_signals or ["balanced_or_neutral_macro_tone"],
        )

    if net > 0:
        conf = min(0.58 + 0.14 * net, 0.96)
        return MacroSentimentResult(
            headline=text,
            stance="hawkish",
            confidence=round(conf, 3),
            analyzer="rule_based",
            signals=matched_signals,
        )

    conf = min(0.58 + 0.14 * abs(net), 0.96)
    return MacroSentimentResult(
        headline=text,
        stance="dovish",
        confidence=round(conf, 3),
        analyzer="rule_based",
        signals=matched_signals,
    )


def analyze_macro_sentiment(headline: Optional[str]) -> MacroSentimentResult:
    """
    Classify macro-economic news headline into hawkish / dovish / neutral.
    Uses ProsusAI/finbert when ENABLE_FINBERT=true and available, blended with
    central-bank rule cues; otherwise uses fast deterministic rule-based scoring.
    """
    text = (headline or "").strip()
    if not text:
        return _analyze_rule_based_macro("")

    rule_res = _analyze_rule_based_macro(text)
    clf = _get_finbert_pipeline()
    if clf is None:
        return rule_res

    try:
        preds = clf(text[:512])
        top = preds[0] if isinstance(preds, list) and preds else {}
        label = str(top.get("label", "neutral")).lower()
        score = float(top.get("score", 0.5))

        # Map FinBERT polarity + rule cues to monetary/treasury stance:
        # Explicit central-bank rate-hike/cut rules take priority on ambiguity,
        # while FinBERT negative risk-off maps to hawkish/defensive treasury posture
        # and positive risk-on maps to dovish/accommodative posture.
        if rule_res.stance != "neutral" and rule_res.confidence >= 0.78:
            stance = rule_res.stance
        elif label == "negative":
            stance = "hawkish"
        elif label == "positive":
            stance = "dovish"
        else:
            stance = rule_res.stance

        return MacroSentimentResult(
            headline=text,
            stance=stance,
            confidence=round(score, 3),
            analyzer="finbert",
            signals=[f"finbert:{label}({score:.2f})", *rule_res.signals],
        )
    except Exception:
        return rule_res


def _round_idr_step(amount: int, step: int = 50_000) -> int:
    return max(step, int(round(amount / float(step))) * step)


def build_eip712_policy_typed_data(
    telemetry: MerchantTelemetry,
    action: PolicyAction,
    recommended_opex_cap_idr: int,
    risk_score: int,
    ttl_seconds: int = 3600,
) -> Eip712TypedData:
    """Build standard EIP-712 TypedData ready for eth_signTypedData_v4 by the merchant."""
    config = get_chain_config()
    deadline = int(time.time()) + ttl_seconds

    return Eip712TypedData(
        domain={
            "name": "MeraSentinelMerchantAccount",
            "version": "1",
            "chainId": telemetry.chainId,
            "verifyingContract": telemetry.merchantAddress,
        },
        types={
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "TreasuryPolicyUpdate": [
                {"name": "merchant", "type": "address"},
                {"name": "delegateImplementation", "type": "address"},
                {"name": "action", "type": "string"},
                {"name": "recommendedOpexCapIDR", "type": "uint256"},
                {"name": "riskScore", "type": "uint256"},
                {"name": "nonce", "type": "uint256"},
                {"name": "deadline", "type": "uint256"},
            ],
        },
        primaryType="TreasuryPolicyUpdate",
        message={
            "merchant": telemetry.merchantAddress,
            "delegateImplementation": config.merchantAccount7702,
            "action": action,
            "recommendedOpexCapIDR": recommended_opex_cap_idr,
            "riskScore": risk_score,
            "nonce": telemetry.vaults.policyNonce,
            "deadline": deadline,
        },
    )


def evaluate_treasury_policy(
    telemetry: MerchantTelemetry,
    macro_headline: Optional[str] = None,
) -> TreasuryPolicyRecommendation:
    """
    Evaluate merchant treasury posture combining:
    1. OpEx liquidity ratio vs daily UMKM volume
    2. Credit line utilization & credit score from MerchantCreditLine
    3. Macro-economic headline financial sentiment (hawkish / dovish / neutral)
    """
    daily_vol = max(telemetry.vaults.estimatedDailyVolumeIDR, 1)
    opex_bal = telemetry.vaults.opexBalanceIDR
    current_cap = telemetry.vaults.currentOpexCapIDR
    sidrx_bal = telemetry.vaults.sIdrxBalanceIDR

    liquidity_ratio = round(opex_bal / float(daily_vol), 2)
    credit_util = round(telemetry.credit.utilizationRatio, 4)
    credit_score = telemetry.credit.creditScore

    # 1) Liquidity risk component (12 - 42 pts)
    if liquidity_ratio < 1.0:
        liq_points = 42
    elif liquidity_ratio < 1.5:
        liq_points = 34
    elif liquidity_ratio < 2.2:
        liq_points = 26
    elif liquidity_ratio <= 3.5:
        liq_points = 20
    else:
        liq_points = 14

    # 2) Credit utilization & score component (0 - 38 pts)
    util_points = min(int(round(credit_util * 32)), 32)
    score_penalty = max(0, min(int(round((760 - credit_score) / 20.0)), 6))
    credit_points = util_points + score_penalty

    # 3) Macro sentiment component (-14 to +22 pts)
    macro = analyze_macro_sentiment(macro_headline)
    if macro.stance == "hawkish":
        macro_adj = int(round(14 + 8 * macro.confidence))
    elif macro.stance == "dovish":
        macro_adj = -int(round(8 + 6 * macro.confidence))
    else:
        macro_adj = 4

    # 4) EIP-7702 smart-guardrail status component (0 or 5 pts)
    gov_points = 0 if telemetry.eip7702.isDelegated else 5

    raw_risk = liq_points + credit_points + macro_adj + gov_points
    risk_score = min(max(raw_risk, 0), 100)

    # Policy Action & Target OpEx Cap determination
    if (
        risk_score >= 55
        or credit_util >= 0.72
        or liquidity_ratio < 1.35
        or (macro.stance == "hawkish" and risk_score >= 48)
    ):
        action: PolicyAction = "TIGHTEN_OPEX_CAP"
        tighten_pct = min(max(0.12 + (risk_score - 45) * 0.004, 0.12), 0.30)
        target_cap = _round_idr_step(int(current_cap * (1.0 - tighten_pct)))
        floor_cap = _round_idr_step(max(int(daily_vol * 1.05), 500_000))
        recommended_cap = min(max(target_cap, floor_cap), max(current_cap - 50_000, 500_000))
    elif (
        (risk_score <= 26 or (macro.stance == "dovish" and risk_score <= 38))
        and credit_util <= 0.62
        and liquidity_ratio >= 1.8
        and macro.stance != "hawkish"
    ):
        action = "RAISE_OPEX_CAP"
        boost_pct = 0.20 if macro.stance == "dovish" else 0.12
        max_prudent_cap = _round_idr_step(opex_bal + int(sidrx_bal * 0.25))
        target_cap = _round_idr_step(int(current_cap * (1.0 + boost_pct)))
        recommended_cap = max(min(target_cap, max_prudent_cap), current_cap + 50_000)
    else:
        action = "HOLD"
        recommended_cap = current_cap

    # Build concise, transparent rationale in Bahasa Indonesia
    util_pct_str = f"{credit_util * 100:.1f}%"
    rationale_parts = [
        f"Rasio likuiditas OpEx berada di {liquidity_ratio:.2f}x volume harian UMKM "
        f"(Rp {opex_bal:,} vs Rp {daily_vol:,}/hari)",
        f"utilisasi kredit MerchantCreditLine {util_pct_str} (skor kredit {credit_score})",
        f"sentimen makro terdeteksi '{macro.stance}' ({macro.analyzer}, conf {macro.confidence:.2f}).",
    ]
    if action == "TIGHTEN_OPEX_CAP":
        decision_summary = (
            f"Skor risiko {risk_score}/100 mengindikasikan perlunya pengetatan plafon OpEx "
            f"dari Rp {current_cap:,} ke Rp {recommended_cap:,} guna mengamankan cadangan sIDRX dan Tax Escrow."
        )
    elif action == "RAISE_OPEX_CAP":
        decision_summary = (
            f"Skor risiko rendah ({risk_score}/100) dan buffer likuiditas sehat mendukung ekspansi modal kerja: "
            f"plafon OpEx direkomendasikan naik dari Rp {current_cap:,} ke Rp {recommended_cap:,}."
        )
    else:
        decision_summary = (
            f"Skor risiko moderat ({risk_score}/100); pertahankan plafon OpEx saat ini di Rp {recommended_cap:,} "
            f"sambil menjaga disiplin alokasi sIDRX dan Tax Escrow."
        )

    rationale = "; ".join(rationale_parts) + " " + decision_summary

    eip712 = build_eip712_policy_typed_data(
        telemetry=telemetry,
        action=action,
        recommended_opex_cap_idr=recommended_cap,
        risk_score=risk_score,
    )

    return TreasuryPolicyRecommendation(
        action=action,
        recommendedOpexCapIDR=recommended_cap,
        currentOpexCapIDR=current_cap,
        riskScore=risk_score,
        rationale=rationale,
        macroSentiment=macro,
        metrics=RiskBreakdown(
            opexLiquidityRatio=liquidity_ratio,
            creditUtilizationRatio=credit_util,
            liquidityRiskPoints=liq_points,
            creditRiskPoints=credit_points,
            macroRiskAdjustment=macro_adj,
            governanceRiskPoints=gov_points,
        ),
        eip712TypedData=eip712,
    )

"""FastAPI entrypoint for Mera Sentinel Treasury Policy & Risk Engine."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.relayer import (
    ExecutePolicyRequest,
    ExecutePolicyResponse,
    PolicyNonceConflictError,
    PolicyValidationError,
    execute_gasless_policy,
)
from app.risk_engine import (
    Eip712TypedData,
    MacroSentimentResult,
    PolicyAction,
    RiskBreakdown,
    evaluate_treasury_policy,
    is_finbert_enabled,
)
from app.telemetry import (
    ChainConfig,
    MerchantTelemetry,
    fetch_merchant_telemetry,
    get_chain_config,
)

app = FastAPI(
    title="Mera Sentinel Engine",
    description="AI-assisted EIP-7702 UMKM Treasury Risk & Gasless Policy Relayer on Base Sepolia",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "mera-sentinel-engine"
    timestamp: str
    sentimentMode: str
    chain: ChainConfig


class AnalyzeTreasuryRequest(BaseModel):
    merchantAddress: str = Field(
        ...,
        description="Merchant EOA / EIP-7702 address on Base Sepolia (0x...)",
        examples=["0x742d35Cc6634C0532925a3b844Bc454e4438f44e"],
    )
    macroHeadline: Optional[str] = Field(
        default=None,
        description="Optional macro-economic news headline for sentiment adjustment",
        examples=["Bank Indonesia menaikkan suku bunga BI-Rate di tengah tekanan inflasi"],
    )


class AnalyzeTreasuryResponse(BaseModel):
    merchantAddress: str
    action: PolicyAction
    recommendedOpexCapIDR: int
    currentOpexCapIDR: int
    riskScore: int = Field(ge=0, le=100)
    rationale: str
    eip712TypedData: Eip712TypedData
    macroSentiment: MacroSentimentResult
    metrics: RiskBreakdown
    telemetry: MerchantTelemetry


@app.get("/api/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Return engine health status and active Base Sepolia contract configuration."""
    return HealthResponse(
        status="ok",
        service="mera-sentinel-engine",
        timestamp=datetime.now(timezone.utc).isoformat(),
        sentimentMode="finbert_optional_enabled" if is_finbert_enabled() else "deterministic_rule_based",
        chain=get_chain_config(),
    )


@app.post("/api/analyze-treasury", response_model=AnalyzeTreasuryResponse)
def analyze_treasury(payload: AnalyzeTreasuryRequest) -> AnalyzeTreasuryResponse:
    """Fetch Base Sepolia merchant telemetry and compute treasury policy + EIP-712 payload."""
    try:
        telemetry = fetch_merchant_telemetry(payload.merchantAddress)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    recommendation = evaluate_treasury_policy(
        telemetry=telemetry,
        macro_headline=payload.macroHeadline,
    )

    return AnalyzeTreasuryResponse(
        merchantAddress=telemetry.merchantAddress,
        action=recommendation.action,
        recommendedOpexCapIDR=recommendation.recommendedOpexCapIDR,
        currentOpexCapIDR=recommendation.currentOpexCapIDR,
        riskScore=recommendation.riskScore,
        rationale=recommendation.rationale,
        eip712TypedData=recommendation.eip712TypedData,
        macroSentiment=recommendation.macroSentiment,
        metrics=recommendation.metrics,
        telemetry=telemetry,
    )


@app.post("/api/execute-policy", response_model=ExecutePolicyResponse)
def execute_policy(payload: ExecutePolicyRequest) -> ExecutePolicyResponse:
    """Verify signed EIP-712 policy payload and execute gasless update via Base Sepolia relayer."""
    try:
        return execute_gasless_policy(payload)
    except PolicyValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PolicyNonceConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

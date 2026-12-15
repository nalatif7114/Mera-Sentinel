"""Test suite for Mera Sentinel v1.1 FastAPI Treasury, Bilingual NLP & Gasless Relayer."""

from __future__ import annotations

import copy
import time

from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi.testclient import TestClient

from app.main import app
from app.risk_engine import analyze_macro_sentiment
from app.telemetry import parse_eip7702_code, reset_applied_policy_state

client = TestClient(app)
SAMPLE_MERCHANT = "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"
EXPECTED_7702_DELEGATE = "0x698fD5327708E106583Aef141f5781bB4C3e5445"


def test_health_and_cors() -> None:
    response = client.get("/api/health", headers={"Origin": "http://localhost:5174"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5174"
    body = response.json()
    assert body["status"] == "ok"
    assert body["chain"]["chainId"] == 84532
    assert body["chain"]["merchantAccount7702"].lower() == EXPECTED_7702_DELEGATE.lower()


def test_indonesian_bilingual_macro_phrases() -> None:
    id_hawkish_phrases = [
        "Bank sentral memutuskan menaikkan suku bunga acuan bulan ini",
        "BI-Rate naik 25 bps merespons volatilitas global",
        "Pelaku usaha mewaspadai tekanan inflasi pangan menjelang akhir tahun",
        "Perbankan mengantisipasi pengetatan likuiditas pasar uang",
        "Importir bahan baku terdampak pelemahan rupiah terhadap dolar AS",
    ]
    for headline in id_hawkish_phrases:
        res = analyze_macro_sentiment(headline)
        assert res.stance == "hawkish", f"Expected hawkish for '{headline}', got {res.stance}"

    id_dovish_phrases = [
        "Bank Indonesia berpeluang menurunkan suku bunga pada kuartal depan",
        "Keputusan pangkas suku bunga disambut positif sektor ritel",
        "BPS mencatat inflasi terkendali di kisaran target nasional",
        "Pemerintah menggulirkan stimulus ekonomi bagi sektor produktif",
        "Indeks keyakinan konsumen menunjukkan daya beli meningkat signifikan",
    ]
    for headline in id_dovish_phrases:
        res = analyze_macro_sentiment(headline)
        assert res.stance == "dovish", f"Expected dovish for '{headline}', got {res.stance}"


def test_dashboard_english_presets() -> None:
    hawk = analyze_macro_sentiment(
        "Federal Reserve signals higher-for-longer rates amid sticky inflation; USD/IDR volatility spikes"
    )
    assert hawk.stance == "hawkish"

    dove = analyze_macro_sentiment(
        "Bank Indonesia cuts benchmark rate as domestic retail consumption surges ahead of holiday season"
    )
    assert dove.stance == "dovish"

    neut = analyze_macro_sentiment(
        "Regional MSME QRIS transaction volume remains stable with low FX fluctuation"
    )
    assert neut.stance == "neutral"


def test_eip7702_bytecode_parser() -> None:
    raw_code = bytes.fromhex("ef0100" + EXPECTED_7702_DELEGATE[2:])
    parsed = parse_eip7702_code(raw_code, EXPECTED_7702_DELEGATE)
    assert parsed.isDelegated is True
    assert parsed.matchesMerchantAccount7702 is True
    assert parsed.delegatedTo == EXPECTED_7702_DELEGATE


def test_analyze_treasury_policy_and_eip712_signature() -> None:
    reset_applied_policy_state()

    res_hawk = client.post(
        "/api/analyze-treasury",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "macroHeadline": "BI-Rate naik di tengah tekanan inflasi dan pelemahan rupiah",
        },
    )
    assert res_hawk.status_code == 200
    hawk_json = res_hawk.json()
    assert hawk_json["macroSentiment"]["stance"] == "hawkish"
    assert hawk_json["action"] == "TIGHTEN_OPEX_CAP"
    assert hawk_json["recommendedOpexCapIDR"] < hawk_json["currentOpexCapIDR"]

    res_dove = client.post(
        "/api/analyze-treasury",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "macroHeadline": "Bank Indonesia pangkas suku bunga saat inflasi terkendali dan daya beli meningkat",
        },
    )
    assert res_dove.status_code == 200
    dove_json = res_dove.json()
    assert dove_json["macroSentiment"]["stance"] == "dovish"
    assert dove_json["action"] == "RAISE_OPEX_CAP"
    assert dove_json["recommendedOpexCapIDR"] > dove_json["currentOpexCapIDR"]

    # Invalid address check
    res_invalid = client.post("/api/analyze-treasury", json={"merchantAddress": "0x123"})
    assert res_invalid.status_code == 400


def test_execute_policy_gasless_state_transition_and_replay_protection() -> None:
    reset_applied_policy_state()

    # 1) Fetch initial treasury analysis (nonce 0)
    res_init = client.post(
        "/api/analyze-treasury",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "macroHeadline": "BI-Rate naik di tengah tekanan inflasi dan pelemahan rupiah",
        },
    )
    assert res_init.status_code == 200
    init_data = res_init.json()
    typed_data = init_data["eip712TypedData"]
    initial_cap = init_data["currentOpexCapIDR"]
    target_cap = init_data["recommendedOpexCapIDR"]
    assert typed_data["message"]["nonce"] == 0
    assert target_cap != initial_cap

    # Sign typed_data with a valid ECDSA signer
    signer = Account.create()
    signable = encode_typed_data(full_message=typed_data)
    signed = signer.sign_message(signable)
    sig_hex = "0x" + signed.signature.hex().removeprefix("0x")

    # 2) Reject forged / mismatched signature with HTTP 400
    attacker = Account.create()
    forged_signed = attacker.sign_message(signable)
    forged_sig_hex = "0x" + forged_signed.signature.hex().removeprefix("0x")

    res_forged = client.post(
        "/api/execute-policy",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "signerAddress": signer.address,  # claims to be signer, signed by attacker
            "signature": forged_sig_hex,
            "eip712TypedData": typed_data,
        },
    )
    assert res_forged.status_code == 400, res_forged.text

    # 3) Reject expired deadline with HTTP 400
    expired_typed_data = copy.deepcopy(typed_data)
    expired_typed_data["message"]["deadline"] = int(time.time()) - 60
    expired_signed = signer.sign_message(encode_typed_data(full_message=expired_typed_data))
    res_expired = client.post(
        "/api/execute-policy",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "signerAddress": signer.address,
            "signature": "0x" + expired_signed.signature.hex().removeprefix("0x"),
            "eip712TypedData": expired_typed_data,
        },
    )
    assert res_expired.status_code == 400, res_expired.text

    # 4) Execute valid signed policy -> HTTP 200
    res_exec = client.post(
        "/api/execute-policy",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "signerAddress": signer.address,
            "signature": sig_hex,
            "eip712TypedData": typed_data,
        },
    )
    assert res_exec.status_code == 200, res_exec.text
    exec_json = res_exec.json()
    assert exec_json["status"] == "executed"
    assert exec_json["executionMode"] in {"onchain_live", "relayer_simulated"}
    assert exec_json["gasSponsored"] is True
    assert exec_json["appliedOpexCapIDR"] == target_cap
    assert exec_json["nextNonce"] == 1
    assert exec_json["txHash"].startswith("0x") and len(exec_json["txHash"]) == 66
    assert exec_json["explorerUrl"] == f"https://sepolia.basescan.org/tx/{exec_json['txHash']}"

    # 5) Re-query /api/analyze-treasury -> verify currentOpexCapIDR & nonce updated
    res_after = client.post(
        "/api/analyze-treasury",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "macroHeadline": "Regional MSME QRIS transaction volume remains stable with low FX fluctuation",
        },
    )
    assert res_after.status_code == 200
    after_data = res_after.json()
    assert after_data["currentOpexCapIDR"] == target_cap
    assert after_data["telemetry"]["vaults"]["currentOpexCapIDR"] == target_cap
    assert after_data["telemetry"]["vaults"]["policyNonce"] == 1
    assert after_data["eip712TypedData"]["message"]["nonce"] == 1

    # 6) Replay old nonce (0) with valid signature -> rejected with HTTP 409
    res_replay = client.post(
        "/api/execute-policy",
        json={
            "merchantAddress": SAMPLE_MERCHANT,
            "signerAddress": signer.address,
            "signature": sig_hex,
            "eip712TypedData": typed_data,
        },
    )
    assert res_replay.status_code == 409, res_replay.text

    reset_applied_policy_state()


if __name__ == "__main__":
    test_health_and_cors()
    test_indonesian_bilingual_macro_phrases()
    test_dashboard_english_presets()
    test_eip7702_bytecode_parser()
    test_analyze_treasury_policy_and_eip712_signature()
    test_execute_policy_gasless_state_transition_and_replay_protection()
    print("ALL_ENGINE_TESTS_PASSED (6/6)")

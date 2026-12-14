"""Test suite for Mera Sentinel FastAPI Treasury & Bilingual Risk Engine."""

from __future__ import annotations

from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi.testclient import TestClient

from app.main import app
from app.risk_engine import analyze_macro_sentiment
from app.telemetry import parse_eip7702_code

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

    # Validate EIP-712 cryptographic signing & recovery
    signable = encode_typed_data(full_message=hawk_json["eip712TypedData"])
    signer = Account.create()
    signed = signer.sign_message(signable)
    recovered = Account.recover_message(signable, signature=signed.signature)
    assert recovered == signer.address

    # Invalid address check
    res_invalid = client.post("/api/analyze-treasury", json={"merchantAddress": "0x123"})
    assert res_invalid.status_code == 400


if __name__ == "__main__":
    test_health_and_cors()
    test_indonesian_bilingual_macro_phrases()
    test_dashboard_english_presets()
    test_eip7702_bytecode_parser()
    test_analyze_treasury_policy_and_eip712_signature()
    print("ALL_ENGINE_TESTS_PASSED (5/5)")

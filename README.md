# Mera Sentinel

**Autonomous EIP-7702 Treasury & Macro Risk Copilot for MSMEs on Base Sepolia (`84532`)**

Mera Sentinel is a non-custodial AI treasury risk engine and institutional decision desk built on top of **Meris Protocol**. It reads real-time on-chain telemetry from EIP-7702 delegated merchant smart accounts on Base Sepolia, combines vault liquidity and credit-line utilization with bilingual (English/Indonesian) macro-financial sentiment analysis, and produces cryptographically signable **EIP-712** policy updates (`TreasuryPolicyUpdate`) without ever taking custody of merchant private keys.

---

## System Architecture

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ 1. Base Sepolia On-Chain Telemetry (Chain ID: 84532)                         │
│    • web3.py JSON-RPC reader with deterministic timeout fallback             │
│    • EIP-7702 delegation verification via eth_getCode (0xef0100 || target)   │
│    • 3-Vault metrics: Liquid OpEx vs Cap, ERC-4626 sIDRX, 0.5% Tax Escrow    │
│    • MerchantCreditLine metrics: Credit Score & Active Debt Utilization      │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       │
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 2. FastAPI + FinBERT / Bilingual Macro Risk Engine (Port 8000)               │
│    • Quantitative scoring (0–100): OpEx daily-volume coverage + credit load  │
│    • Macro NLP: Optional ProsusAI/finbert lazy pipeline + fast deterministic │
│      English/Indonesian central-bank & FX lexicon (Hawkish/Dovish/Neutral)   │
│    • Policy output: RAISE_OPEX_CAP | TIGHTEN_OPEX_CAP | HOLD + EIP-712 JSON  │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       │
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 3. Non-Custodial EIP-712 Policy Signer Dashboard (Port 5174)                 │
│    • React 19 + TypeScript + Vite + Tailwind CSS + Viem financial terminal   │
│    • Inspectable EIP-712 TreasuryPolicyUpdate domain, types, & nonce payload │
│    • Dual signing modes:                                                     │
│      1) Injected Browser Wallet (window.ethereum / eth_signTypedData_v4)     │
│      2) Client-side Demo Ephemeral Signer (viem/accounts + ECDSA recovery)   │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## Meris Protocol Contracts (Stage 7 — Base Sepolia `84532`)

| Contract | Address | Role in Mera Sentinel |
| :--- | :--- | :--- |
| **`MerchantAccount7702`** | [`0x698fD5327708E106583Aef141f5781bB4C3e5445`](https://sepolia.basescan.org/address/0x698fD5327708E106583Aef141f5781bB4C3e5445) | EIP-7702 Type `0x04` smart treasury implementation (OpEx cap, sIDRX yield reserve, 0.5% tax escrow, policy nonce) |
| **`MerchantCreditLine`** | [`0x40Ad77D8bB8153c742d49EFBDB7c1c587d7FD45E`](https://sepolia.basescan.org/address/0x40Ad77D8bB8153c742d49EFBDB7c1c587d7FD45E) | Cash-flow-backed credit facility providing on-chain merchant credit score, credit limit, and active debt |
| **`MockUSDC`** | [`0x2A92e81C723b33b35c3172542E1a18499C377ADF`](https://sepolia.basescan.org/address/0x2A92e81C723b33b35c3172542E1a18499C377ADF) | Settlement & reserve token queried for ERC-20 balance and IDR liquidity equivalence |

---

## Repository Structure

```text
Mera Sentinel/
├── engine/                 # Python FastAPI + web3.py + Pydantic risk engine (:8000)
│   ├── app/
│   │   ├── main.py         # REST endpoints (/api/health, /api/analyze-treasury, /api/execute-policy)
│   │   ├── relayer.py      # EIP-712 verification & dual-mode Base Sepolia gasless relayer (v1.1)
│   │   ├── telemetry.py    # Base Sepolia RPC reader, EIP-7702 parser & resilient fallback
│   │   └── risk_engine.py  # Treasury risk model, FinBERT/bilingual NLP & EIP-712 builder
│   ├── .env.example        # Base Sepolia RPC & Stage 7 contract configuration
│   ├── requirements.txt    # Python dependencies
│   └── test_engine.py      # Bilingual sentiment, API, CORS & EIP-712 cryptographic tests
└── dashboard/              # React + TypeScript + Vite + Tailwind + Viem terminal (:5174)
    ├── src/
    │   ├── App.tsx         # Treasury telemetry cards, risk gauge & policy console
    │   ├── signer.ts       # EIP-1193 wallet & Viem ephemeral EIP-712 signing + ECDSA recovery
    │   └── types.ts        # Strict TypeScript schemas mirroring FastAPI responses
    └── vite.config.ts      # Dev server locked to port 5174
```

---

## Getting Started

### 1. Start the Risk Engine (`port 8000`)

```bash
cd engine
cp .env.example .env
pip install -r requirements.txt

# Run automated test suite
python test_engine.py

# Launch FastAPI server on http://localhost:8000
uvicorn app.main:app --reload --port 8000
```

> **Optional FinBERT Mode:** By default, Mera Sentinel uses its sub-millisecond deterministic bilingual (EN/ID) financial macro classifier so builds and cold starts never download large model weights. Set `ENABLE_FINBERT=true` in `engine/.env` (with `transformers` and `torch` installed) to enable lazy `ProsusAI/finbert` inference blended with central-bank rule signals.

### 2. Start the Dashboard (`port 5174`)

```bash
cd dashboard
npm install

# Typecheck & verify production bundle
npm run typecheck
npm run build

# Launch Vite dev server on http://localhost:5174
npm run dev
```

Open `http://localhost:5174` in your browser while the FastAPI backend is running on `http://localhost:8000`.

---

## API Reference

### `GET /api/health`
Returns engine readiness, active sentiment analyzer mode, and Base Sepolia contract configuration.

### `POST /api/analyze-treasury`
Evaluates on-chain merchant telemetry and optional macro-economic news headline.

**Request:**
```json
{
  "merchantAddress": "0x742d35Cc6634C0532925a3b844Bc454e4438f44e",
  "macroHeadline": "Bank Indonesia menaikkan suku bunga BI-Rate di tengah tekanan inflasi"
}
```

**Response Highlights:**
- `action`: `"RAISE_OPEX_CAP"` | `"TIGHTEN_OPEX_CAP"` | `"HOLD"`
- `recommendedOpexCapIDR`: Target liquid OpEx ceiling in IDR (`Rp 50,000` increments)
- `riskScore`: Normalized `0–100` composite treasury risk score
- `rationale`: Human-readable quantitative explanation of liquidity, credit, and macro factors
- `eip712TypedData`: Complete `eth_signTypedData_v4` payload (`TreasuryPolicyUpdate`) bound to `chainId: 84532` and the merchant's verifying address

### `POST /api/execute-policy` *(v1.1 Gasless Relayer)*
Verifies the merchant's cryptographic EIP-712 signature (`encode_typed_data` + `Account.recover_message`), enforces deadline and replay-safe `policyNonce` checks (`HTTP 400` on invalid/expired signature, `HTTP 409` on stale nonce), and executes the OpEx cap update via dual relayer mode:
- **`onchain_live`**: Broadcasts `setOpexCap(uint256)` on Base Sepolia (`84532`) when `RELAYER_PRIVATE_KEY` is configured and the merchant EOA is EIP-7702 delegated.
- **`relayer_simulated`**: Persists verified `currentOpexCapIDR` and `policyNonce + 1` state transitions with deterministic keccak256 transaction receipts when running without a funded relayer key.

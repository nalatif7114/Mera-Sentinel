"""On-chain telemetry reader for Base Sepolia (Chain ID 84532)."""

from __future__ import annotations

import hashlib
import os
import time
from typing import Any, Literal, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from web3 import Web3

load_dotenv()

DEFAULT_RPC_URL = "https://sepolia.base.org"
DEFAULT_CHAIN_ID = 84532
DEFAULT_MERCHANT_ACCOUNT_7702 = "0x698fD5327708E106583Aef141f5781bB4C3e5445"
DEFAULT_MERCHANT_CREDIT_LINE = "0x40Ad77D8bB8153c742d49EFBDB7c1c587d7FD45E"
DEFAULT_MOCK_USDC = "0x2A92e81C723b33b35c3172542E1a18499C377ADF"
USD_TO_IDR_RATE = 16_000
EIP7702_MAGIC_PREFIX = bytes.fromhex("ef0100")

ERC20_MIN_ABI: list[dict[str, Any]] = [
    {
        "constant": True,
        "inputs": [{"name": "account", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [],
        "name": "decimals",
        "outputs": [{"name": "", "type": "uint8"}],
        "stateMutability": "view",
        "type": "function",
    },
]

MERCHANT_VAULT_PROBE_ABI: list[dict[str, Any]] = [
    {
        "inputs": [],
        "name": "opexCap",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "opexBalance",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "sIdrxBalance",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "taxEscrowBalance",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "nonce",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
]

CREDIT_LINE_PROBE_ABI: list[dict[str, Any]] = [
    {
        "inputs": [{"name": "merchant", "type": "address"}],
        "name": "creditScore",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [{"name": "merchant", "type": "address"}],
        "name": "activeDebt",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [{"name": "merchant", "type": "address"}],
        "name": "creditLimit",
        "outputs": [{"name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [{"name": "merchant", "type": "address"}],
        "name": "creditLines",
        "outputs": [
            {"name": "creditLimit", "type": "uint256"},
            {"name": "activeDebt", "type": "uint256"},
            {"name": "creditScore", "type": "uint256"},
        ],
        "stateMutability": "view",
        "type": "function",
    },
]


class ChainConfig(BaseModel):
    rpcUrl: str
    chainId: int
    merchantAccount7702: str
    merchantCreditLine: str
    mockUsdc: str


class Eip7702Status(BaseModel):
    isDelegated: bool = Field(description="Whether eth_getCode has EIP-7702 0xef0100 prefix")
    delegatedTo: Optional[str] = Field(default=None, description="Target implementation address if delegated")
    matchesMerchantAccount7702: bool = Field(default=False)
    codeHex: str = Field(default="0x")


class VaultMetrics(BaseModel):
    opexBalanceIDR: int = Field(description="Liquid OpEx vault balance in IDR")
    currentOpexCapIDR: int = Field(description="Active OpEx spending cap in IDR")
    sIdrxBalanceIDR: int = Field(description="Yield-bearing sIDRX reserve balance in IDR")
    taxEscrowBalanceIDR: int = Field(description="Ring-fenced UMKM tax escrow (0.5% PPh Final) in IDR")
    estimatedDailyVolumeIDR: int = Field(description="Estimated daily UMKM transaction volume in IDR")
    policyNonce: int = Field(default=0, description="Replay-protection nonce for EIP-712 policy updates")


class CreditMetrics(BaseModel):
    creditScore: int = Field(ge=300, le=850, description="On-chain merchant credit score (300-850)")
    creditLimitIDR: int = Field(ge=0, description="Approved credit line ceiling in IDR")
    activeDebtIDR: int = Field(ge=0, description="Currently drawn / outstanding debt in IDR")
    utilizationRatio: float = Field(ge=0.0, description="Active debt divided by credit limit")


class MerchantTelemetry(BaseModel):
    merchantAddress: str
    chainId: int
    ethBalance: float
    usdcBalance: float
    idrxEquivalentIDR: int
    eip7702: Eip7702Status
    vaults: VaultMetrics
    credit: CreditMetrics
    dataSource: Literal["onchain", "onchain_with_estimates", "mock_fallback"]
    rpcNote: Optional[str] = None


class AppliedPolicyOverride(BaseModel):
    currentOpexCapIDR: int
    policyNonce: int
    lastTxHash: Optional[str] = None
    updatedAt: float


# In-memory ledger for gasless relayer policy updates (verified EIP-712 settlements)
_APPLIED_POLICY_STATE: dict[str, AppliedPolicyOverride] = {}


def get_applied_policy_override(merchant_address: str) -> Optional[AppliedPolicyOverride]:
    """Retrieve the latest relayer-applied OpEx cap and nonce for a merchant, if any."""
    checksum = normalize_merchant_address(merchant_address)
    return _APPLIED_POLICY_STATE.get(checksum.lower())


def record_applied_policy_state(
    merchant_address: str,
    new_opex_cap_idr: int,
    next_nonce: int,
    tx_hash: Optional[str] = None,
) -> AppliedPolicyOverride:
    """Persist verified EIP-712 policy update so subsequent telemetry queries reflect new cap & nonce."""
    checksum = normalize_merchant_address(merchant_address)
    override = AppliedPolicyOverride(
        currentOpexCapIDR=int(new_opex_cap_idr),
        policyNonce=int(next_nonce),
        lastTxHash=tx_hash,
        updatedAt=time.time(),
    )
    _APPLIED_POLICY_STATE[checksum.lower()] = override
    return override


def reset_applied_policy_state(merchant_address: Optional[str] = None) -> None:
    """Clear stored policy state (all merchants or a single merchant) for clean testing."""
    if merchant_address is None:
        _APPLIED_POLICY_STATE.clear()
        return
    checksum = normalize_merchant_address(merchant_address)
    _APPLIED_POLICY_STATE.pop(checksum.lower(), None)


def _apply_override_to_vaults(address: str, vaults: VaultMetrics) -> VaultMetrics:
    override = _APPLIED_POLICY_STATE.get(address.lower())
    if override is None:
        return vaults
    if vaults.policyNonce > override.policyNonce:
        return vaults
    return vaults.model_copy(
        update={
            "currentOpexCapIDR": override.currentOpexCapIDR,
            "policyNonce": override.policyNonce,
        }
    )


def get_chain_config() -> ChainConfig:
    """Read Base Sepolia configuration from environment variables."""
    return ChainConfig(
        rpcUrl=os.getenv("RPC_URL", DEFAULT_RPC_URL),
        chainId=int(os.getenv("CHAIN_ID", str(DEFAULT_CHAIN_ID))),
        merchantAccount7702=Web3.to_checksum_address(
            os.getenv("MERCHANT_ACCOUNT_7702", DEFAULT_MERCHANT_ACCOUNT_7702)
        ),
        merchantCreditLine=Web3.to_checksum_address(
            os.getenv("MERCHANT_CREDIT_LINE", DEFAULT_MERCHANT_CREDIT_LINE)
        ),
        mockUsdc=Web3.to_checksum_address(
            os.getenv("MOCK_USDC", DEFAULT_MOCK_USDC)
        ),
    )


def normalize_merchant_address(address: str) -> str:
    """Validate and convert an Ethereum address to EIP-55 checksum format."""
    cleaned = (address or "").strip()
    if not Web3.is_address(cleaned):
        raise ValueError(f"Invalid Ethereum merchantAddress: '{address}'")
    return Web3.to_checksum_address(cleaned)


def parse_eip7702_code(code_bytes: bytes, expected_delegate: str) -> Eip7702Status:
    """Inspect account bytecode for EIP-7702 delegation designator (0xef0100 || address)."""
    if not code_bytes:
        return Eip7702Status(
            isDelegated=False,
            delegatedTo=None,
            matchesMerchantAccount7702=False,
            codeHex="0x",
        )

    code_hex = "0x" + code_bytes.hex()
    if len(code_bytes) >= 23 and code_bytes[:3] == EIP7702_MAGIC_PREFIX:
        target = Web3.to_checksum_address("0x" + code_bytes[3:23].hex())
        return Eip7702Status(
            isDelegated=True,
            delegatedTo=target,
            matchesMerchantAccount7702=(target.lower() == expected_delegate.lower()),
            codeHex=code_hex,
        )

    return Eip7702Status(
        isDelegated=False,
        delegatedTo=None,
        matchesMerchantAccount7702=False,
        codeHex=code_hex,
    )


def _deterministic_seed(address: str) -> int:
    digest = hashlib.sha256(address.lower().encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big")


def _build_realistic_baseline(address: str, config: ChainConfig) -> tuple[VaultMetrics, CreditMetrics]:
    """Generate deterministic, realistic Indonesian UMKM vault & credit baselines for fallback/uninitialized state."""
    seed = _deterministic_seed(address)

    daily_volume_idr = 3_500_000 + (seed % 4_500_000)  # Rp 3.5M - Rp 8.0M / day
    daily_volume_idr = round(daily_volume_idr, -4)

    opex_days = 1.6 + ((seed >> 8) % 28) / 10.0  # 1.6x - 4.4x daily volume
    opex_balance_idr = round(int(daily_volume_idr * opex_days), -4)
    current_opex_cap_idr = round(int(daily_volume_idr * 2.5), -5)
    sidrx_balance_idr = round(int(daily_volume_idr * (4.0 + ((seed >> 12) % 40) / 10.0)), -4)
    tax_escrow_idr = round(int(daily_volume_idr * 30 * 0.005), -3)  # 0.5% PPh Final UMKM monthly accrual

    credit_score = 640 + (seed % 165)  # 640 - 804
    credit_limit_idr = 25_000_000 + ((seed >> 4) % 50_000_000)
    credit_limit_idr = round(credit_limit_idr, -5)
    util_pct = 0.18 + ((seed >> 16) % 55) / 100.0  # 18% - 72%
    active_debt_idr = round(int(credit_limit_idr * util_pct), -4)

    vaults = VaultMetrics(
        opexBalanceIDR=opex_balance_idr,
        currentOpexCapIDR=max(current_opex_cap_idr, 1_000_000),
        sIdrxBalanceIDR=sidrx_balance_idr,
        taxEscrowBalanceIDR=tax_escrow_idr,
        estimatedDailyVolumeIDR=daily_volume_idr,
        policyNonce=0,
    )
    credit = CreditMetrics(
        creditScore=min(max(credit_score, 300), 850),
        creditLimitIDR=credit_limit_idr,
        activeDebtIDR=active_debt_idr,
        utilizationRatio=round(active_debt_idr / max(credit_limit_idr, 1), 4),
    )
    return vaults, credit


def _build_mock_telemetry(address: str, config: ChainConfig, reason: str) -> MerchantTelemetry:
    """Return realistic UMKM telemetry when Base Sepolia RPC times out or is unreachable."""
    vaults, credit = _build_realistic_baseline(address, config)
    vaults = _apply_override_to_vaults(address, vaults)
    total_idr = vaults.opexBalanceIDR + vaults.sIdrxBalanceIDR + vaults.taxEscrowBalanceIDR
    usdc_equiv = round(total_idr / USD_TO_IDR_RATE, 2)

    return MerchantTelemetry(
        merchantAddress=address,
        chainId=config.chainId,
        ethBalance=0.0425,
        usdcBalance=usdc_equiv,
        idrxEquivalentIDR=total_idr,
        eip7702=Eip7702Status(
            isDelegated=True,
            delegatedTo=config.merchantAccount7702,
            matchesMerchantAccount7702=True,
            codeHex="0xef0100" + config.merchantAccount7702[2:].lower(),
        ),
        vaults=vaults,
        credit=credit,
        dataSource="mock_fallback",
        rpcNote=reason,
    )


def _safe_call(fn: Any, default: Optional[int] = None) -> Optional[int]:
    try:
        val = fn.call()
        return int(val)
    except Exception:
        return default


def _token_units_to_idr(raw_amount: int, decimals: int) -> int:
    """Convert MockUSDC (6 decimals) or IDRX token raw units into IDR integer amount."""
    human_tokens = raw_amount / float(10**decimals)
    return int(round(human_tokens * USD_TO_IDR_RATE))


def fetch_merchant_telemetry(
    merchant_address: str,
    rpc_timeout_seconds: float = 4.0,
) -> MerchantTelemetry:
    """
    Read Base Sepolia (84532) on-chain state for a merchant:
    - ETH & MockUSDC/IDRX balance
    - EIP-7702 delegation status via eth_getCode
    - OpEx / sIDRX / Tax Escrow vault metrics
    - Credit score & active debt from MerchantCreditLine
    Falls back gracefully to realistic deterministic UMKM metrics if RPC times out.
    """
    checksum_merchant = normalize_merchant_address(merchant_address)
    config = get_chain_config()

    try:
        w3 = Web3(
            Web3.HTTPProvider(
                config.rpcUrl,
                request_kwargs={"timeout": rpc_timeout_seconds},
            )
        )

        # Core RPC queries (will raise on timeout / connection error -> mock_fallback)
        eth_wei = w3.eth.get_balance(checksum_merchant)
        code_bytes = bytes(w3.eth.get_code(checksum_merchant))
        eip7702_status = parse_eip7702_code(code_bytes, config.merchantAccount7702)

        # ERC-20 MockUSDC / IDRX balance
        usdc_contract = w3.eth.contract(address=config.mockUsdc, abi=ERC20_MIN_ABI)
        decimals = _safe_call(usdc_contract.functions.decimals(), default=6) or 6
        raw_token_balance = _safe_call(
            usdc_contract.functions.balanceOf(checksum_merchant),
            default=0,
        ) or 0

        usdc_balance = round(raw_token_balance / float(10**decimals), 6)
        idrx_equivalent_idr = _token_units_to_idr(raw_token_balance, decimals)

        baseline_vaults, baseline_credit = _build_realistic_baseline(checksum_merchant, config)
        used_estimates = False

        # Probe delegated MerchantAccount7702 vault getters if bytecode exists on merchant account
        opex_cap_raw = None
        opex_bal_raw = None
        sidrx_bal_raw = None
        tax_bal_raw = None
        nonce_val = 0

        if len(code_bytes) > 0:
            vault_contract = w3.eth.contract(
                address=checksum_merchant,
                abi=MERCHANT_VAULT_PROBE_ABI,
            )
            opex_cap_raw = _safe_call(vault_contract.functions.opexCap())
            opex_bal_raw = _safe_call(vault_contract.functions.opexBalance())
            sidrx_bal_raw = _safe_call(vault_contract.functions.sIdrxBalance())
            tax_bal_raw = _safe_call(vault_contract.functions.taxEscrowBalance())
            nonce_val = _safe_call(vault_contract.functions.nonce(), default=0) or 0

        if any(v is not None and v > 0 for v in (opex_cap_raw, opex_bal_raw, sidrx_bal_raw, tax_bal_raw)):
            opex_idr = (
                _token_units_to_idr(opex_bal_raw, decimals)
                if opex_bal_raw is not None
                else baseline_vaults.opexBalanceIDR
            )
            cap_idr = (
                _token_units_to_idr(opex_cap_raw, decimals)
                if opex_cap_raw and opex_cap_raw > 0
                else baseline_vaults.currentOpexCapIDR
            )
            sidrx_idr = (
                _token_units_to_idr(sidrx_bal_raw, decimals)
                if sidrx_bal_raw is not None
                else baseline_vaults.sIdrxBalanceIDR
            )
            tax_idr = (
                _token_units_to_idr(tax_bal_raw, decimals)
                if tax_bal_raw is not None
                else baseline_vaults.taxEscrowBalanceIDR
            )
            daily_vol_idr = max(round(int((opex_idr + sidrx_idr) * 0.25), -4), 1_500_000)
            vaults = VaultMetrics(
                opexBalanceIDR=opex_idr,
                currentOpexCapIDR=cap_idr,
                sIdrxBalanceIDR=sidrx_idr,
                taxEscrowBalanceIDR=tax_idr,
                estimatedDailyVolumeIDR=daily_vol_idr,
                policyNonce=nonce_val,
            )
        elif idrx_equivalent_idr > 0:
            # Derive realistic bucket split from actual on-chain MockUSDC balance (55% OpEx, 40% sIDRX, 5% Tax Escrow)
            used_estimates = True
            opex_idr = int(round(idrx_equivalent_idr * 0.55))
            sidrx_idr = int(round(idrx_equivalent_idr * 0.40))
            tax_idr = max(idrx_equivalent_idr - opex_idr - sidrx_idr, 0)
            daily_vol_idr = max(int(round(idrx_equivalent_idr * 0.22, -4)), 1_500_000)
            vaults = VaultMetrics(
                opexBalanceIDR=opex_idr,
                currentOpexCapIDR=max(int(round(daily_vol_idr * 2.2, -5)), 1_000_000),
                sIdrxBalanceIDR=sidrx_idr,
                taxEscrowBalanceIDR=tax_idr,
                estimatedDailyVolumeIDR=daily_vol_idr,
                policyNonce=nonce_val,
            )
        else:
            used_estimates = True
            vaults = baseline_vaults.model_copy(update={"policyNonce": nonce_val})

        # Probe MerchantCreditLine on Base Sepolia
        credit_contract = w3.eth.contract(
            address=config.merchantCreditLine,
            abi=CREDIT_LINE_PROBE_ABI,
        )
        onchain_score = _safe_call(credit_contract.functions.creditScore(checksum_merchant))
        onchain_debt = _safe_call(credit_contract.functions.activeDebt(checksum_merchant))
        onchain_limit = _safe_call(credit_contract.functions.creditLimit(checksum_merchant))

        if onchain_limit is None and onchain_score is None:
            try:
                line_tuple = credit_contract.functions.creditLines(checksum_merchant).call()
                if isinstance(line_tuple, (list, tuple)) and len(line_tuple) >= 3:
                    onchain_limit = int(line_tuple[0])
                    onchain_debt = int(line_tuple[1])
                    onchain_score = int(line_tuple[2])
            except Exception:
                pass

        if onchain_limit and onchain_limit > 0:
            limit_idr = _token_units_to_idr(onchain_limit, decimals)
            debt_idr = _token_units_to_idr(onchain_debt or 0, decimals)
            raw_score = onchain_score if onchain_score and onchain_score > 0 else baseline_credit.creditScore
            normalized_score = min(max(raw_score, 300), 850)
            credit = CreditMetrics(
                creditScore=normalized_score,
                creditLimitIDR=limit_idr,
                activeDebtIDR=debt_idr,
                utilizationRatio=round(debt_idr / max(limit_idr, 1), 4),
            )
        else:
            used_estimates = True
            credit = baseline_credit

        vaults = _apply_override_to_vaults(checksum_merchant, vaults)

        return MerchantTelemetry(
            merchantAddress=checksum_merchant,
            chainId=config.chainId,
            ethBalance=round(float(Web3.from_wei(eth_wei, "ether")), 6),
            usdcBalance=usdc_balance,
            idrxEquivalentIDR=idrx_equivalent_idr if idrx_equivalent_idr > 0 else (
                vaults.opexBalanceIDR + vaults.sIdrxBalanceIDR + vaults.taxEscrowBalanceIDR
            ),
            eip7702=eip7702_status,
            vaults=vaults,
            credit=credit,
            dataSource="onchain_with_estimates" if used_estimates else "onchain",
            rpcNote=(
                "On-chain balances & EIP-7702 code verified; uninitialized vault/credit slots hydrated with UMKM estimates."
                if used_estimates
                else None
            ),
        )
    except Exception as exc:
        return _build_mock_telemetry(
            checksum_merchant,
            config,
            reason=f"Base Sepolia RPC fallback activated: {type(exc).__name__}: {exc}",
        )

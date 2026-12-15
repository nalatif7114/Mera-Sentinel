"""Gasless EIP-712 policy verification and Base Sepolia relayer execution."""

from __future__ import annotations

import os
import time
from typing import Any, Literal

from eth_account import Account
from eth_account.messages import encode_typed_data
from pydantic import BaseModel, Field
from web3 import Web3

from app.risk_engine import Eip712TypedData
from app.telemetry import (
    fetch_merchant_telemetry,
    get_chain_config,
    normalize_merchant_address,
    record_applied_policy_state,
)

BASE_SEPOLIA_EXPLORER_TX = "https://sepolia.basescan.org/tx"

MERCHANT_ACCOUNT_7702_EXEC_ABI: list[dict[str, Any]] = [
    {
        "inputs": [{"name": "recommendedOpexCapIDR", "type": "uint256"}],
        "name": "setOpexCap",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    }
]


class PolicyValidationError(Exception):
    """Raised when EIP-712 signature, addresses, domain, or deadline are invalid (HTTP 400)."""


class PolicyNonceConflictError(Exception):
    """Raised when signed EIP-712 policy nonce does not match active merchant policyNonce (HTTP 409)."""


class ExecutePolicyRequest(BaseModel):
    merchantAddress: str = Field(..., description="Target merchant EOA / EIP-7702 address")
    signerAddress: str = Field(..., description="Expected ECDSA signer address (wallet or ephemeral)")
    signature: str = Field(..., description="65-byte hex EIP-712 signature (0x...)")
    eip712TypedData: Eip712TypedData


class ExecutePolicyResponse(BaseModel):
    status: Literal["executed"] = "executed"
    executionMode: Literal["onchain_live", "relayer_simulated"]
    txHash: str
    explorerUrl: str
    gasSponsored: bool = True
    appliedOpexCapIDR: int
    nextNonce: int


def _format_tx_hash(raw_hex: str) -> str:
    cleaned = raw_hex.strip().lower().removeprefix("0x")
    return f"0x{cleaned}"


def get_relayer_private_key() -> str:
    """Read optional RELAYER_PRIVATE_KEY from environment without exposing secrets."""
    return os.getenv("RELAYER_PRIVATE_KEY", "").strip()


def verify_eip712_policy_signature(
    merchant_address: str,
    signer_address: str,
    signature: str,
    typed_data: Eip712TypedData,
) -> tuple[str, str, int, int]:
    """
    Validate EIP-712 domain, deadline, and cryptographic secp256k1 signature.
    Returns (checksum_merchant, recovered_signer, recommended_opex_cap_idr, signed_nonce).
    Raises PolicyValidationError (HTTP 400) on any mismatch or expired deadline.
    """
    try:
        checksum_merchant = normalize_merchant_address(merchant_address)
    except ValueError as exc:
        raise PolicyValidationError(str(exc)) from exc

    try:
        checksum_signer = normalize_merchant_address(signer_address)
    except ValueError as exc:
        raise PolicyValidationError(f"Invalid signerAddress: '{signer_address}'") from exc

    clean_sig = (signature or "").strip()
    if not clean_sig.startswith("0x") or len(clean_sig) != 132:
        raise PolicyValidationError("Malformed EIP-712 signature hex (expected 65-byte 0x hex string).")

    config = get_chain_config()
    domain = typed_data.domain or {}
    message = typed_data.message or {}

    # Verify EIP-712 domain integrity
    domain_chain_id = int(domain.get("chainId", 0))
    if domain_chain_id != config.chainId:
        raise PolicyValidationError(
            f"EIP-712 domain chainId mismatch: expected {config.chainId}, got {domain_chain_id}."
        )

    verifying_contract = str(domain.get("verifyingContract", ""))
    if not Web3.is_address(verifying_contract) or (
        Web3.to_checksum_address(verifying_contract) != checksum_merchant
    ):
        raise PolicyValidationError(
            "EIP-712 domain verifyingContract does not match merchantAddress."
        )

    # Verify message payload fields & expiration
    msg_merchant = str(message.get("merchant", ""))
    if not Web3.is_address(msg_merchant) or (
        Web3.to_checksum_address(msg_merchant) != checksum_merchant
    ):
        raise PolicyValidationError("EIP-712 message.merchant does not match merchantAddress.")

    try:
        deadline = int(message["deadline"])
        signed_nonce = int(message["nonce"])
        recommended_cap_idr = int(message["recommendedOpexCapIDR"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PolicyValidationError(f"Incomplete or invalid EIP-712 message fields: {exc}") from exc

    if recommended_cap_idr <= 0:
        raise PolicyValidationError("recommendedOpexCapIDR must be positive.")

    now_ts = int(time.time())
    if deadline < now_ts:
        raise PolicyValidationError(
            f"EIP-712 policy signature expired (deadline {deadline} < current timestamp {now_ts})."
        )

    # Cryptographic eth_signTypedData_v4 verification via eth_account
    try:
        full_msg_dict = typed_data.model_dump()
        signable = encode_typed_data(full_message=full_msg_dict)
        recovered_raw = Account.recover_message(signable, signature=clean_sig)
        recovered_address = Web3.to_checksum_address(recovered_raw)
    except Exception as exc:
        raise PolicyValidationError(f"Cryptographic EIP-712 signature verification failed: {exc}") from exc

    if recovered_address.lower() != checksum_signer.lower() and (
        recovered_address.lower() != checksum_merchant.lower()
    ):
        raise PolicyValidationError(
            f"Signature recovery mismatch: recovered {recovered_address}, "
            f"expected signer {checksum_signer} (or merchant {checksum_merchant})."
        )

    # Also enforce exact match when signerAddress was explicitly supplied
    if recovered_address.lower() != checksum_signer.lower():
        raise PolicyValidationError(
            f"Signature recovery mismatch: recovered {recovered_address} != signerAddress {checksum_signer}."
        )

    return checksum_merchant, recovered_address, recommended_cap_idr, signed_nonce


def _broadcast_live_7702_tx(
    checksum_merchant: str,
    recommended_cap_idr: int,
    relayer_pk: str,
) -> str:
    """Submit live gasless setOpexCap(uint256) transaction to delegated EIP-7702 merchant EOA on Base Sepolia."""
    config = get_chain_config()
    w3 = Web3(Web3.HTTPProvider(config.rpcUrl, request_kwargs={"timeout": 15.0}))
    relayer_account = Account.from_key(relayer_pk)

    merchant_contract = w3.eth.contract(
        address=checksum_merchant,
        abi=MERCHANT_ACCOUNT_7702_EXEC_ABI,
    )

    nonce = w3.eth.get_transaction_count(relayer_account.address, "pending")
    latest_block = w3.eth.get_block("latest")
    base_fee = int(latest_block.get("baseFeePerGas", w3.to_wei(0.01, "gwei")))
    priority_fee = w3.to_wei(0.01, "gwei")
    max_fee = base_fee * 2 + priority_fee

    fn_call = merchant_contract.functions.setOpexCap(recommended_cap_idr)
    try:
        gas_est = int(fn_call.estimate_gas({"from": relayer_account.address}) * 1.25)
    except Exception:
        gas_est = 120_000

    tx_dict = fn_call.build_transaction(
        {
            "chainId": config.chainId,
            "from": relayer_account.address,
            "nonce": nonce,
            "gas": gas_est,
            "maxFeePerGas": max_fee,
            "maxPriorityFeePerGas": priority_fee,
        }
    )

    signed_tx = relayer_account.sign_transaction(tx_dict)
    raw_tx_hash = w3.eth.send_raw_transaction(signed_tx.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(raw_tx_hash, timeout=45)

    if int(receipt.get("status", 0)) != 1:
        raise PolicyValidationError("On-chain setOpexCap transaction reverted on Base Sepolia.")

    return _format_tx_hash(receipt["transactionHash"].hex())


def execute_gasless_policy(payload: ExecutePolicyRequest) -> ExecutePolicyResponse:
    """
    Verify EIP-712 authorization, enforce replay-safe policyNonce, and execute
    either live on Base Sepolia (if RELAYER_PRIVATE_KEY is configured and merchant
    is EIP-7702 delegated) or via deterministic Verified Relayer Fallback.
    """
    checksum_merchant, recovered_signer, recommended_cap_idr, signed_nonce = (
        verify_eip712_policy_signature(
            merchant_address=payload.merchantAddress,
            signer_address=payload.signerAddress,
            signature=payload.signature,
            typed_data=payload.eip712TypedData,
        )
    )

    telemetry = fetch_merchant_telemetry(checksum_merchant)
    active_nonce = telemetry.vaults.policyNonce

    if signed_nonce != active_nonce:
        raise PolicyNonceConflictError(
            f"Stale or out-of-order EIP-712 policy nonce: signed nonce {signed_nonce}, "
            f"current active policyNonce is {active_nonce}."
        )

    next_nonce = active_nonce + 1
    relayer_pk = get_relayer_private_key()
    can_execute_live = (
        bool(relayer_pk)
        and telemetry.dataSource != "mock_fallback"
        and telemetry.eip7702.isDelegated
    )

    if can_execute_live:
        tx_hash = _broadcast_live_7702_tx(
            checksum_merchant=checksum_merchant,
            recommended_cap_idr=recommended_cap_idr,
            relayer_pk=relayer_pk,
        )
        execution_mode: Literal["onchain_live", "relayer_simulated"] = "onchain_live"
    else:
        config = get_chain_config()
        canonical_envelope = (
            f"MeraSentinel:v1.1:{config.chainId}:{checksum_merchant.lower()}:"
            f"{recovered_signer.lower()}:{signed_nonce}:{recommended_cap_idr}:"
            f"{payload.signature.strip().lower()}"
        )
        digest_hex = Web3.keccak(text=canonical_envelope).hex()
        tx_hash = _format_tx_hash(digest_hex)
        execution_mode = "relayer_simulated"

    record_applied_policy_state(
        merchant_address=checksum_merchant,
        new_opex_cap_idr=recommended_cap_idr,
        next_nonce=next_nonce,
        tx_hash=tx_hash,
    )

    return ExecutePolicyResponse(
        status="executed",
        executionMode=execution_mode,
        txHash=tx_hash,
        explorerUrl=f"{BASE_SEPOLIA_EXPLORER_TX}/{tx_hash}",
        gasSponsored=True,
        appliedOpexCapIDR=recommended_cap_idr,
        nextNonce=next_nonce,
    )

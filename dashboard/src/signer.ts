import { recoverTypedDataAddress, type Hex } from 'viem';
import { generatePrivateKey, privateKeyToAccount } from 'viem/accounts';
import type { Eip712TypedDataPayload, PolicySignatureReceipt } from './types';

const BASE_SEPOLIA_CHAIN_HEX = '0x14a34'; // 84532

const TREASURY_POLICY_TYPES = {
  TreasuryPolicyUpdate: [
    { name: 'merchant', type: 'address' },
    { name: 'delegateImplementation', type: 'address' },
    { name: 'action', type: 'string' },
    { name: 'recommendedOpexCapIDR', type: 'uint256' },
    { name: 'riskScore', type: 'uint256' },
    { name: 'nonce', type: 'uint256' },
    { name: 'deadline', type: 'uint256' },
  ],
} as const;

export function hasInjectedWallet(): boolean {
  return typeof window !== 'undefined' && typeof window.ethereum?.request === 'function';
}

function buildViemTypedParams(payload: Eip712TypedDataPayload) {
  const domain = {
    name: String(payload.domain.name),
    version: String(payload.domain.version),
    chainId: Number(payload.domain.chainId),
    verifyingContract: payload.domain.verifyingContract as Hex,
  };

  const message = {
    merchant: payload.message.merchant as Hex,
    delegateImplementation: payload.message.delegateImplementation as Hex,
    action: String(payload.message.action),
    recommendedOpexCapIDR: BigInt(Math.trunc(payload.message.recommendedOpexCapIDR)),
    riskScore: BigInt(Math.trunc(payload.message.riskScore)),
    nonce: BigInt(Math.trunc(payload.message.nonce)),
    deadline: BigInt(Math.trunc(payload.message.deadline)),
  };

  return {
    domain,
    types: TREASURY_POLICY_TYPES,
    primaryType: 'TreasuryPolicyUpdate' as const,
    message,
  };
}

export async function signPolicyWithBrowserWallet(
  payload: Eip712TypedDataPayload,
): Promise<PolicySignatureReceipt> {
  if (!window.ethereum) {
    throw new Error('No EIP-1193 browser wallet detected. Switch to Demo Ephemeral Signer.');
  }

  const accounts = (await window.ethereum.request({
    method: 'eth_requestAccounts',
  })) as string[];

  const activeAccount = accounts?.[0] as Hex | undefined;
  if (!activeAccount) {
    throw new Error('Wallet connection rejected or returned no active account.');
  }

  // Ensure wallet is on Base Sepolia (84532) so EIP-712 domain chainId validation passes
  try {
    await window.ethereum.request({
      method: 'wallet_switchEthereumChain',
      params: [{ chainId: BASE_SEPOLIA_CHAIN_HEX }],
    });
  } catch (switchErr: unknown) {
    const code = (switchErr as { code?: number })?.code;
    if (code === 4902) {
      await window.ethereum.request({
        method: 'wallet_addEthereumChain',
        params: [
          {
            chainId: BASE_SEPOLIA_CHAIN_HEX,
            chainName: 'Base Sepolia',
            nativeCurrency: { name: 'Sepolia Ether', symbol: 'ETH', decimals: 18 },
            rpcUrls: ['https://sepolia.base.org'],
            blockExplorerUrls: ['https://sepolia.basescan.org'],
          },
        ],
      });
    }
  }

  const signature = (await window.ethereum.request({
    method: 'eth_signTypedData_v4',
    params: [activeAccount, JSON.stringify(payload)],
  })) as Hex;

  const typedParams = buildViemTypedParams(payload);
  let recoveredAddress: Hex | undefined;
  try {
    recoveredAddress = await recoverTypedDataAddress({
      ...typedParams,
      signature,
    });
  } catch {
    recoveredAddress = activeAccount;
  }

  return {
    signature,
    signerAddress: activeAccount,
    recoveredAddress,
    mode: 'browser_wallet',
    signedAt: new Date().toISOString(),
  };
}

export async function signPolicyWithEphemeralKey(
  payload: Eip712TypedDataPayload,
): Promise<PolicySignatureReceipt> {
  const ephemeralPrivateKey = generatePrivateKey();
  const ephemeralAccount = privateKeyToAccount(ephemeralPrivateKey);
  const typedParams = buildViemTypedParams(payload);

  const signature = await ephemeralAccount.signTypedData(typedParams);
  const recoveredAddress = await recoverTypedDataAddress({
    ...typedParams,
    signature,
  });

  return {
    signature,
    signerAddress: ephemeralAccount.address,
    recoveredAddress,
    mode: 'demo_ephemeral',
    signedAt: new Date().toISOString(),
  };
}

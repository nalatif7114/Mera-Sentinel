export type PolicyAction = 'RAISE_OPEX_CAP' | 'TIGHTEN_OPEX_CAP' | 'HOLD';
export type MacroStance = 'hawkish' | 'dovish' | 'neutral';
export type TelemetrySource = 'onchain' | 'onchain_with_estimates' | 'mock_fallback';

export interface ChainConfig {
  rpcUrl: string;
  chainId: number;
  merchantAccount7702: string;
  merchantCreditLine: string;
  mockUsdc: string;
}

export interface HealthResponse {
  status: string;
  service: string;
  timestamp: string;
  sentimentMode: string;
  chain: ChainConfig;
}

export interface Eip7702Status {
  isDelegated: boolean;
  delegatedTo: string | null;
  matchesMerchantAccount7702: boolean;
  codeHex: string;
}

export interface VaultMetrics {
  opexBalanceIDR: number;
  currentOpexCapIDR: number;
  sIdrxBalanceIDR: number;
  taxEscrowBalanceIDR: number;
  estimatedDailyVolumeIDR: number;
  policyNonce: number;
}

export interface CreditMetrics {
  creditScore: number;
  creditLimitIDR: number;
  activeDebtIDR: number;
  utilizationRatio: number;
}

export interface MerchantTelemetry {
  merchantAddress: string;
  chainId: number;
  ethBalance: number;
  usdcBalance: number;
  idrxEquivalentIDR: number;
  eip7702: Eip7702Status;
  vaults: VaultMetrics;
  credit: CreditMetrics;
  dataSource: TelemetrySource;
  rpcNote: string | null;
}

export interface MacroSentimentResult {
  headline: string | null;
  stance: MacroStance;
  confidence: number;
  analyzer: 'finbert' | 'rule_based';
  signals: string[];
}

export interface RiskBreakdown {
  opexLiquidityRatio: number;
  creditUtilizationRatio: number;
  liquidityRiskPoints: number;
  creditRiskPoints: number;
  macroRiskAdjustment: number;
  governanceRiskPoints: number;
}

export interface Eip712Field {
  name: string;
  type: string;
}

export interface Eip712TypedDataPayload {
  domain: {
    name: string;
    version: string;
    chainId: number;
    verifyingContract: string;
  };
  types: Record<string, Eip712Field[]>;
  primaryType: string;
  message: {
    merchant: string;
    delegateImplementation: string;
    action: string;
    recommendedOpexCapIDR: number;
    riskScore: number;
    nonce: number;
    deadline: number;
  };
}

export interface AnalyzeTreasuryResponse {
  merchantAddress: string;
  action: PolicyAction;
  recommendedOpexCapIDR: number;
  currentOpexCapIDR: number;
  riskScore: number;
  rationale: string;
  eip712TypedData: Eip712TypedDataPayload;
  macroSentiment: MacroSentimentResult;
  metrics: RiskBreakdown;
  telemetry: MerchantTelemetry;
}

export type SignerMode = 'browser_wallet' | 'demo_ephemeral';

export interface PolicySignatureReceipt {
  signature: `0x${string}`;
  signerAddress: `0x${string}`;
  recoveredAddress?: `0x${string}`;
  mode: SignerMode;
  signedAt: string;
}

export type ExecutionMode = 'onchain_live' | 'relayer_simulated';

export interface ExecutePolicyResponse {
  status: 'executed';
  executionMode: ExecutionMode;
  txHash: string;
  explorerUrl: string;
  gasSponsored: boolean;
  appliedOpexCapIDR: number;
  nextNonce: number;
}

export interface Eip1193Provider {
  request: (args: { method: string; params?: unknown[] }) => Promise<unknown>;
  isMetaMask?: boolean;
  isCoinbaseWallet?: boolean;
}

declare global {
  interface Window {
    ethereum?: Eip1193Provider;
  }
}

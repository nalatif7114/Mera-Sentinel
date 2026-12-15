import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  Database,
  ExternalLink,
  FileCode2,
  KeyRound,
  Landmark,
  Lock,
  Minus,
  RefreshCw,
  Scale,
  Send,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingDown,
  TrendingUp,
  Wallet,
  Zap,
} from 'lucide-react';
import {
  hasInjectedWallet,
  signPolicyWithBrowserWallet,
  signPolicyWithEphemeralKey,
} from './signer';
import type {
  AnalyzeTreasuryResponse,
  ExecutePolicyResponse,
  HealthResponse,
  MacroStance,
  PolicyAction,
  PolicySignatureReceipt,
  SignerMode,
} from './types';

const API_BASE_URL = 'http://localhost:8000';
const SAMPLE_MERCHANT_ADDRESS = '0x742d35Cc6634C0532925a3b844Bc454e4438f44e';

interface MacroPreset {
  id: MacroStance;
  label: string;
  tag: string;
  headline: string;
}

const MACRO_PRESETS: MacroPreset[] = [
  {
    id: 'hawkish',
    label: 'Hawkish',
    tag: 'RATE TIGHTENING',
    headline:
      'Federal Reserve signals higher-for-longer rates amid sticky inflation; USD/IDR volatility spikes',
  },
  {
    id: 'dovish',
    label: 'Dovish',
    tag: 'MONETARY EASING',
    headline:
      'Bank Indonesia cuts benchmark rate as domestic retail consumption surges ahead of holiday season',
  },
  {
    id: 'neutral',
    label: 'Neutral',
    tag: 'STEADY FLOW',
    headline:
      'Regional MSME QRIS transaction volume remains stable with low FX fluctuation',
  },
];

const idrFormatter = new Intl.NumberFormat('id-ID', {
  style: 'currency',
  currency: 'IDR',
  maximumFractionDigits: 0,
});

function formatIDR(amount: number): string {
  return idrFormatter.format(Math.round(amount));
}

function shortenHex(hex: string, lead = 6, tail = 4): string {
  if (!hex || hex.length <= lead + tail + 2) return hex;
  return `${hex.slice(0, lead)}…${hex.slice(-tail)}`;
}

function getActionMeta(action: PolicyAction) {
  switch (action) {
    case 'RAISE_OPEX_CAP':
      return {
        label: 'RAISE_OPEX_CAP',
        caption: 'Expand Working Capital Ceiling',
        badgeClass: 'bg-emerald-500/12 text-emerald-300 border-emerald-500/35',
        borderAccent: 'border-l-emerald-400',
        Icon: ArrowUpRight,
      };
    case 'TIGHTEN_OPEX_CAP':
      return {
        label: 'TIGHTEN_OPEX_CAP',
        caption: 'Defensive Liquidity Guardrail',
        badgeClass: 'bg-red-500/12 text-red-300 border-red-500/35',
        borderAccent: 'border-l-red-400',
        Icon: ArrowDownRight,
      };
    case 'HOLD':
    default:
      return {
        label: 'HOLD',
        caption: 'Maintain Active Treasury Policy',
        badgeClass: 'bg-amber-500/12 text-amber-300 border-amber-500/35',
        borderAccent: 'border-l-amber-400',
        Icon: Minus,
      };
  }
}

function getStanceMeta(stance: MacroStance) {
  switch (stance) {
    case 'hawkish':
      return {
        label: 'HAWKISH',
        badgeClass: 'bg-red-500/12 text-red-300 border-red-500/35',
        Icon: TrendingUp,
      };
    case 'dovish':
      return {
        label: 'DOVISH',
        badgeClass: 'bg-emerald-500/12 text-emerald-300 border-emerald-500/35',
        Icon: TrendingDown,
      };
    case 'neutral':
    default:
      return {
        label: 'NEUTRAL',
        badgeClass: 'bg-slate-500/15 text-slate-300 border-slate-500/35',
        Icon: Scale,
      };
  }
}

function RiskScoreGauge({ score }: { score: number }) {
  const clamped = Math.max(0, Math.min(100, score));
  const radius = 56;
  const circumference = Math.PI * radius;
  const strokeDashoffset = circumference - (clamped / 100) * circumference;

  const tone =
    clamped >= 55
      ? { stroke: '#F87171', text: 'text-red-400', zone: 'ELEVATED RISK' }
      : clamped <= 32
        ? { stroke: '#34D399', text: 'text-emerald-400', zone: 'LOW RISK' }
        : { stroke: '#FBBF24', text: 'text-amber-400', zone: 'MODERATE RISK' };

  return (
    <div className="flex flex-col items-center justify-center rounded-md border border-[#1D2632] bg-[#0A0E14] px-4 py-3.5">
      <div className="relative h-[82px] w-[148px]">
        <svg viewBox="0 0 140 80" className="h-full w-full overflow-visible">
          <path
            d="M 14 70 A 56 56 0 0 1 126 70"
            fill="none"
            stroke="#1B2430"
            strokeWidth="10"
            strokeLinecap="butt"
          />
          <path
            d="M 14 70 A 56 56 0 0 1 126 70"
            fill="none"
            stroke={tone.stroke}
            strokeWidth="10"
            strokeLinecap="butt"
            strokeDasharray={circumference}
            strokeDashoffset={strokeDashoffset}
            className="transition-all duration-500 ease-out"
          />
        </svg>
        <div className="absolute inset-x-0 bottom-0 flex flex-col items-center">
          <div className="flex items-baseline gap-0.5 font-mono num-tabular">
            <span className={`text-3xl font-semibold tracking-tight ${tone.text}`}>
              {clamped}
            </span>
            <span className="text-xs text-slate-500">/100</span>
          </div>
        </div>
      </div>
      <span className="mt-1.5 font-mono text-[10px] font-medium tracking-[0.14em] text-slate-400">
        {tone.zone}
      </span>
    </div>
  );
}

export default function App() {
  // Backend health state
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthStatus, setHealthStatus] = useState<'checking' | 'online' | 'offline'>('checking');
  const [latencyMs, setLatencyMs] = useState<number | null>(null);

  // Analysis form inputs
  const [merchantAddress, setMerchantAddress] = useState<string>(SAMPLE_MERCHANT_ADDRESS);
  const [macroHeadline, setMacroHeadline] = useState<string>(MACRO_PRESETS[0].headline);
  const [activePreset, setActivePreset] = useState<MacroStance | 'custom'>('hawkish');

  // Analysis output & request status
  const [analysis, setAnalysis] = useState<AnalyzeTreasuryResponse | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState<boolean>(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);

  // EIP-712 non-custodial signing state
  const walletDetected = useMemo(() => hasInjectedWallet(), []);
  const [signerMode, setSignerMode] = useState<SignerMode>(() =>
    hasInjectedWallet() ? 'browser_wallet' : 'demo_ephemeral',
  );
  const [isTypedDataExpanded, setIsTypedDataExpanded] = useState<boolean>(false);
  const [isSigning, setIsSigning] = useState<boolean>(false);
  const [signatureReceipt, setSignatureReceipt] = useState<PolicySignatureReceipt | null>(null);
  const [signError, setSignError] = useState<string | null>(null);
  const [copiedSig, setCopiedSig] = useState<boolean>(false);

  // Gasless relayer broadcast & BaseScan settlement receipt state
  const [isBroadcasting, setIsBroadcasting] = useState<boolean>(false);
  const [executionReceipt, setExecutionReceipt] = useState<ExecutePolicyResponse | null>(null);
  const [broadcastError, setBroadcastError] = useState<string | null>(null);
  const [copiedTx, setCopiedTx] = useState<boolean>(false);

  const checkBackendHealth = useCallback(async () => {
    setHealthStatus('checking');
    const t0 = performance.now();
    try {
      const response = await fetch(`${API_BASE_URL}/api/health`, {
        method: 'GET',
        headers: { Accept: 'application/json' },
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const data = (await response.json()) as HealthResponse;
      setLatencyMs(Math.round(performance.now() - t0));
      setHealth(data);
      setHealthStatus('online');
      return true;
    } catch {
      setHealthStatus('offline');
      setLatencyMs(null);
      return false;
    }
  }, []);

  const runTreasuryAnalysis = useCallback(
    async (targetAddress: string, headlineText: string, preserveSettlement = false) => {
      const trimmedAddress = targetAddress.trim();
      if (!trimmedAddress) {
        setAnalysisError('Merchant EOA address is required (0x...).');
        return;
      }

      setIsAnalyzing(true);
      setAnalysisError(null);
      setSignatureReceipt(null);
      setSignError(null);
      if (!preserveSettlement) {
        setExecutionReceipt(null);
      }
      setBroadcastError(null);

      try {
        const response = await fetch(`${API_BASE_URL}/api/analyze-treasury`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'application/json',
          },
          body: JSON.stringify({
            merchantAddress: trimmedAddress,
            macroHeadline: headlineText.trim() || null,
          }),
        });

        if (!response.ok) {
          let detail = `HTTP ${response.status}`;
          try {
            const errJson = (await response.json()) as { detail?: string };
            if (errJson?.detail) detail = errJson.detail;
          } catch {
            // keep HTTP status fallback
          }
          throw new Error(detail);
        }

        const result = (await response.json()) as AnalyzeTreasuryResponse;
        setAnalysis(result);
        setHealthStatus('online');
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : 'Unable to reach FastAPI engine.';
        setAnalysisError(
          message.includes('Failed to fetch')
            ? 'Cannot connect to FastAPI engine at http://localhost:8000. Ensure uvicorn is running on port 8000.'
            : message,
        );
      } finally {
        setIsAnalyzing(false);
      }
    },
    [],
  );

  useEffect(() => {
    let mounted = true;
    (async () => {
      const online = await checkBackendHealth();
      if (mounted && online) {
        await runTreasuryAnalysis(SAMPLE_MERCHANT_ADDRESS, MACRO_PRESETS[0].headline);
      }
    })();
    return () => {
      mounted = false;
    };
  }, [checkBackendHealth, runTreasuryAnalysis]);

  const handleSelectPreset = (preset: MacroPreset) => {
    setMacroHeadline(preset.headline);
    setActivePreset(preset.id);
  };

  const handleSignPolicy = async () => {
    if (!analysis) return;
    setIsSigning(true);
    setSignError(null);
    setCopiedSig(false);
    setExecutionReceipt(null);
    setBroadcastError(null);

    try {
      const receipt =
        signerMode === 'browser_wallet'
          ? await signPolicyWithBrowserWallet(analysis.eip712TypedData)
          : await signPolicyWithEphemeralKey(analysis.eip712TypedData);
      setSignatureReceipt(receipt);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'EIP-712 signing failed.';
      setSignError(msg);
    } finally {
      setIsSigning(false);
    }
  };

  const handleBroadcastPolicy = async () => {
    if (!analysis || !signatureReceipt) return;
    setIsBroadcasting(true);
    setBroadcastError(null);
    setCopiedTx(false);

    try {
      const response = await fetch(`${API_BASE_URL}/api/execute-policy`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify({
          merchantAddress: analysis.merchantAddress,
          signerAddress: signatureReceipt.signerAddress,
          signature: signatureReceipt.signature,
          eip712TypedData: analysis.eip712TypedData,
        }),
      });

      if (!response.ok) {
        let detail = `HTTP ${response.status}`;
        try {
          const errJson = (await response.json()) as { detail?: string };
          if (errJson?.detail) detail = errJson.detail;
        } catch {
          // keep fallback status
        }
        throw new Error(detail);
      }

      const execResult = (await response.json()) as ExecutePolicyResponse;
      setExecutionReceipt(execResult);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Gasless relayer broadcast failed.';
      setBroadcastError(msg);
    } finally {
      setIsBroadcasting(false);
    }
  };

  const handleCopyTxHash = async () => {
    if (!executionReceipt) return;
    try {
      await navigator.clipboard.writeText(executionReceipt.txHash);
      setCopiedTx(true);
      setTimeout(() => setCopiedTx(false), 2000);
    } catch {
      // clipboard unavailable
    }
  };

  const handleCopySignature = async () => {
    if (!signatureReceipt) return;
    try {
      await navigator.clipboard.writeText(signatureReceipt.signature);
      setCopiedSig(true);
      setTimeout(() => setCopiedSig(false), 2000);
    } catch {
      // clipboard unavailable
    }
  };

  const telemetry = analysis?.telemetry;
  const eip7702 = telemetry?.eip7702;

  const capDeltaIDR = analysis
    ? analysis.recommendedOpexCapIDR - analysis.currentOpexCapIDR
    : 0;
  const capDeltaPct =
    analysis && analysis.currentOpexCapIDR > 0
      ? (capDeltaIDR / analysis.currentOpexCapIDR) * 100
      : 0;

  const opexCapUsagePct =
    telemetry && telemetry.vaults.currentOpexCapIDR > 0
      ? Math.min(
          100,
          Math.round(
            (telemetry.vaults.opexBalanceIDR / telemetry.vaults.currentOpexCapIDR) * 100,
          ),
        )
      : 0;

  const creditScoreNormalizedPct = telemetry
    ? Math.min(100, Math.max(0, Math.round((telemetry.credit.creditScore / 1000) * 100)))
    : 0;

  const creditUtilPct = telemetry
    ? Number((telemetry.credit.utilizationRatio * 100).toFixed(1))
    : 0;

  return (
    <div className="min-h-screen terminal-grid-bg text-[#E6EDF5] flex flex-col">
      {/* TOP BAR */}
      <header className="sticky top-0 z-30 border-b border-[#1C2530] bg-[#0B0F15]/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-5 py-3">
          {/* Brand Identity */}
          <div className="flex items-center gap-3.5">
            <div className="flex h-9 w-9 items-center justify-center rounded border border-emerald-500/35 bg-emerald-500/10 text-emerald-400">
              <Shield className="h-4.5 w-4.5" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-base font-semibold tracking-tight text-white">
                  Mera Sentinel
                </h1>
                <span className="rounded border border-[#243040] bg-[#121922] px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-400">
                  EIP-7702 DESK
                </span>
              </div>
              <p className="text-xs text-[#8A99AD]">
                Autonomous Treasury &amp; Risk Copilot
              </p>
            </div>
          </div>

          {/* Network & Engine Telemetry Badges */}
          <div className="flex flex-wrap items-center gap-2.5">
            {/* Base Sepolia Badge */}
            <div className="flex items-center gap-2 rounded border border-blue-500/30 bg-blue-500/10 px-3 py-1.5 font-mono text-xs text-blue-300 num-tabular">
              <span className="h-2 w-2 rounded-full bg-blue-400" />
              <span>Base Sepolia ({health?.chain.chainId ?? 84532})</span>
            </div>

            {/* Contract Reference Pill */}
            {health?.chain.merchantAccount7702 && (
              <a
                href={`https://sepolia.basescan.org/address/${health.chain.merchantAccount7702}`}
                target="_blank"
                rel="noreferrer"
                className="hidden items-center gap-1.5 rounded border border-[#1F2937] bg-[#10161F] px-2.5 py-1.5 font-mono text-xs text-slate-300 transition hover:border-slate-600 hover:text-white md:flex"
                title="MerchantAccount7702 Delegate Contract on Base Sepolia"
              >
                <span className="text-slate-500">7702:</span>
                <span>{shortenHex(health.chain.merchantAccount7702)}</span>
                <ExternalLink className="h-3 w-3 text-slate-500" />
              </a>
            )}

            {/* Backend Connection Status Indicator */}
            <button
              type="button"
              onClick={() => void checkBackendHealth()}
              title="Click to re-check GET http://localhost:8000/api/health"
              className={`flex items-center gap-2 rounded border px-3 py-1.5 font-mono text-xs transition num-tabular ${
                healthStatus === 'online'
                  ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/15'
                  : healthStatus === 'checking'
                    ? 'border-amber-500/35 bg-amber-500/10 text-amber-300'
                    : 'border-red-500/35 bg-red-500/10 text-red-300 hover:bg-red-500/15'
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  healthStatus === 'online'
                    ? 'bg-emerald-400'
                    : healthStatus === 'checking'
                      ? 'animate-pulse bg-amber-400'
                      : 'bg-red-400'
                }`}
              />
              <span>
                {healthStatus === 'online'
                  ? `ENGINE ONLINE${latencyMs !== null ? ` · ${latencyMs}ms` : ''}`
                  : healthStatus === 'checking'
                    ? 'PINGING :8000…'
                    : 'ENGINE OFFLINE (:8000)'}
              </span>
              <RefreshCw
                className={`h-3 w-3 opacity-75 ${healthStatus === 'checking' ? 'animate-spin' : ''}`}
              />
            </button>
          </div>
        </div>
      </header>

      {/* MAIN WORKSPACE */}
      <main className="mx-auto grid w-full max-w-[1440px] flex-1 grid-cols-1 gap-5 px-5 py-5 lg:grid-cols-12">
        {/* LEFT COLUMN: INPUT & MACRO SCENARIO CONSOLE (4 cols) */}
        <section className="flex flex-col gap-5 lg:col-span-4">
          <div className="rounded-md border border-[#1C2530] bg-[#0E131B] p-4 shadow-sm">
            <div className="mb-4 flex items-center justify-between border-b border-[#1A222D] pb-3">
              <div className="flex items-center gap-2">
                <Cpu className="h-4 w-4 text-emerald-400" />
                <h2 className="text-xs font-semibold uppercase tracking-[0.1em] text-slate-200">
                  Policy Analysis Console
                </h2>
              </div>
              <span className="font-mono text-[11px] text-slate-500">POST /api/analyze-treasury</span>
            </div>

            {/* Merchant EOA Input */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label
                  htmlFor="merchant-address"
                  className="text-xs font-medium uppercase tracking-[0.06em] text-[#8E9BAE]"
                >
                  Merchant EOA Address
                </label>
                <button
                  type="button"
                  onClick={() => setMerchantAddress(SAMPLE_MERCHANT_ADDRESS)}
                  className="rounded border border-[#253242] bg-[#131B26] px-2 py-0.5 font-mono text-[11px] text-emerald-300 transition hover:border-emerald-500/40 hover:bg-emerald-500/10"
                >
                  Quick-Fill Sample
                </button>
              </div>

              <input
                id="merchant-address"
                type="text"
                spellCheck={false}
                value={merchantAddress}
                onChange={(e) => setMerchantAddress(e.target.value)}
                placeholder="0x..."
                className="w-full rounded border border-[#232F3E] bg-[#090C11] px-3 py-2 font-mono text-xs text-white placeholder-slate-600 focus:border-emerald-500/60 focus:outline-none"
              />

              {/* EIP-7702 Delegation Status Strip */}
              <div className="flex items-center justify-between rounded border border-[#1A2330] bg-[#0A0E14] px-3 py-2">
                <div className="flex items-center gap-2">
                  {eip7702 ? (
                    eip7702.isDelegated ? (
                      <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
                    ) : (
                      <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400" />
                    )
                  ) : (
                    <Database className="h-4 w-4 shrink-0 text-slate-500" />
                  )}
                  <div className="text-[11px]">
                    <span className="text-slate-400">EIP-7702 Status: </span>
                    {eip7702 ? (
                      eip7702.isDelegated ? (
                        <span className="font-mono font-medium text-emerald-300">
                          DELEGATED (0xef0100)
                        </span>
                      ) : (
                        <span className="font-mono font-medium text-amber-300">
                          UNDELEGATED EOA
                        </span>
                      )
                    ) : (
                      <span className="font-mono text-slate-500">AWAITING TELEMETRY</span>
                    )}
                  </div>
                </div>

                {eip7702?.delegatedTo && (
                  <span
                    className="font-mono text-[11px] text-slate-400 num-tabular"
                    title={`Delegated to ${eip7702.delegatedTo}`}
                  >
                    → {shortenHex(eip7702.delegatedTo, 6, 4)}
                  </span>
                )}
              </div>
            </div>

            {/* Macro & Market Headline Input + 3 Presets */}
            <div className="mt-5 space-y-2.5">
              <div className="flex items-center justify-between">
                <label
                  htmlFor="macro-headline"
                  className="text-xs font-medium uppercase tracking-[0.06em] text-[#8E9BAE]"
                >
                  Macro &amp; Market Headline
                </label>
                <span className="font-mono text-[10px] text-slate-500">
                  {health?.sentimentMode === 'finbert_optional_enabled'
                    ? 'FINBERT + LEXICON'
                    : 'DETERMINISTIC NLP'}
                </span>
              </div>

              {/* 3 One-Click Preset Scenario Buttons */}
              <div className="grid grid-cols-3 gap-2">
                {MACRO_PRESETS.map((preset) => {
                  const isSelected =
                    activePreset === preset.id && macroHeadline === preset.headline;
                  const activeTone =
                    preset.id === 'hawkish'
                      ? 'border-red-500/50 bg-red-500/15 text-red-200'
                      : preset.id === 'dovish'
                        ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-200'
                        : 'border-blue-500/50 bg-blue-500/15 text-blue-200';

                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => handleSelectPreset(preset)}
                      className={`flex flex-col items-start rounded border px-2.5 py-2 text-left transition ${
                        isSelected
                          ? activeTone
                          : 'border-[#202B38] bg-[#0A0E14] text-slate-300 hover:border-[#2F3E50] hover:bg-[#111822]'
                      }`}
                    >
                      <span className="text-xs font-semibold">{preset.label}</span>
                      <span className="mt-0.5 font-mono text-[9px] tracking-wider opacity-75">
                        {preset.tag}
                      </span>
                    </button>
                  );
                })}
              </div>

              <textarea
                id="macro-headline"
                rows={3}
                value={macroHeadline}
                onChange={(e) => {
                  setMacroHeadline(e.target.value);
                  setActivePreset('custom');
                }}
                placeholder="Enter macro-economic or FX/interest-rate news headline..."
                className="w-full resize-none rounded border border-[#232F3E] bg-[#090C11] p-3 text-xs leading-relaxed text-slate-100 placeholder-slate-600 focus:border-emerald-500/60 focus:outline-none"
              />
            </div>

            {/* Error Banner */}
            {analysisError && (
              <div className="mt-4 flex items-start gap-2.5 rounded border border-red-500/35 bg-red-500/10 p-3 text-xs text-red-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
                <div className="leading-relaxed">{analysisError}</div>
              </div>
            )}

            {/* Run CTA Button */}
            <button
              type="button"
              disabled={isAnalyzing}
              onClick={() => void runTreasuryAnalysis(merchantAddress, macroHeadline)}
              className="mt-5 flex w-full items-center justify-center gap-2 rounded border border-emerald-400/40 bg-emerald-500 px-4 py-2.5 text-xs font-semibold uppercase tracking-[0.08em] text-[#04120B] transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isAnalyzing ? (
                <>
                  <RefreshCw className="h-4 w-4 animate-spin" />
                  <span>Evaluating On-Chain Telemetry…</span>
                </>
              ) : (
                <>
                  <Activity className="h-4 w-4" />
                  <span>Run Risk &amp; Policy Analysis</span>
                </>
              )}
            </button>
          </div>

          {/* Account & On-Chain Metadata Summary */}
          {telemetry && (
            <div className="rounded-md border border-[#1C2530] bg-[#0E131B] p-4">
              <div className="mb-3 flex items-center justify-between">
                <span className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                  Base Sepolia Account Feed
                </span>
                <span
                  className={`rounded border px-2 py-0.5 font-mono text-[10px] uppercase ${
                    telemetry.dataSource === 'onchain'
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                      : telemetry.dataSource === 'onchain_with_estimates'
                        ? 'border-blue-500/30 bg-blue-500/10 text-blue-300'
                        : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
                  }`}
                >
                  {telemetry.dataSource.replace(/_/g, ' ')}
                </span>
              </div>

              <dl className="grid grid-cols-2 gap-2.5 text-xs">
                <div className="rounded border border-[#18212C] bg-[#090D12] p-2.5">
                  <dt className="text-[10px] uppercase tracking-wider text-slate-500">
                    Gas Balance (ETH)
                  </dt>
                  <dd className="mt-1 font-mono text-sm font-semibold text-slate-100 num-tabular">
                    {telemetry.ethBalance.toFixed(4)} ETH
                  </dd>
                </div>
                <div className="rounded border border-[#18212C] bg-[#090D12] p-2.5">
                  <dt className="text-[10px] uppercase tracking-wider text-slate-500">
                    MockUSDC / Reserve
                  </dt>
                  <dd className="mt-1 font-mono text-sm font-semibold text-slate-100 num-tabular">
                    {telemetry.usdcBalance.toLocaleString('en-US', {
                      maximumFractionDigits: 2,
                    })}{' '}
                    USDC
                  </dd>
                </div>
                <div className="col-span-2 rounded border border-[#18212C] bg-[#090D12] p-2.5 flex items-center justify-between">
                  <dt className="text-[10px] uppercase tracking-wider text-slate-500">
                    Est. Daily QRIS / MSME Volume
                  </dt>
                  <dd className="font-mono text-xs font-semibold text-slate-200 num-tabular">
                    {formatIDR(telemetry.vaults.estimatedDailyVolumeIDR)} / hari
                  </dd>
                </div>
              </dl>

              {telemetry.rpcNote && (
                <p className="mt-2.5 font-mono text-[11px] leading-relaxed text-slate-500">
                  {telemetry.rpcNote}
                </p>
              )}
            </div>
          )}
        </section>

        {/* RIGHT COLUMN: TELEMETRY METRICS, AI DECISION, & EIP-712 SIGNER (8 cols) */}
        <section className="flex flex-col gap-5 lg:col-span-8">
          {!analysis ? (
            <div className="flex min-h-[420px] flex-col items-center justify-center rounded-md border border-dashed border-[#243040] bg-[#0D1219]/70 p-8 text-center">
              <Landmark className="h-9 w-9 text-slate-600" />
              <h2 className="mt-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
                Awaiting Treasury Risk Evaluation
              </h2>
              <p className="mt-1.5 max-w-md text-xs leading-relaxed text-slate-500">
                Select a Merchant EOA address and macro-economic headline on the left console, then
                click <span className="text-emerald-400">Run Risk &amp; Policy Analysis</span> to
                compute vault telemetry and generate a signable EIP-712 policy payload.
              </p>
            </div>
          ) : (
            <>
              {/* 1. VAULT & CREDIT TELEMETRY CARDS */}
              <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-5">
                {/* OpEx Balance vs Cap (2 cols on xl) */}
                <div className="rounded-md border border-[#1C2530] bg-[#0E131B] p-3.5 sm:col-span-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-medium uppercase tracking-[0.07em] text-slate-400">
                      OpEx Vault vs Current Cap
                    </span>
                    <span className="font-mono text-[11px] text-emerald-400 num-tabular">
                      {analysis.metrics.opexLiquidityRatio.toFixed(2)}x Daily Vol
                    </span>
                  </div>
                  <div className="mt-2 flex items-baseline justify-between gap-2 font-mono num-tabular">
                    <span className="text-lg font-semibold text-white">
                      {formatIDR(analysis.telemetry.vaults.opexBalanceIDR)}
                    </span>
                    <span className="text-xs text-slate-400">
                      Cap: {formatIDR(analysis.telemetry.vaults.currentOpexCapIDR)}
                    </span>
                  </div>
                  <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-sm bg-[#1A2330]">
                    <div
                      className="h-full bg-emerald-400 transition-all duration-500"
                      style={{ width: `${opexCapUsagePct}%` }}
                    />
                  </div>
                  <div className="mt-1.5 flex justify-between font-mono text-[10px] text-slate-500 num-tabular">
                    <span>Liquid Buffer Coverage</span>
                    <span>{opexCapUsagePct}% of Active Cap</span>
                  </div>
                </div>

                {/* sIDRX Yield Savings */}
                <div className="rounded-md border border-[#1C2530] bg-[#0E131B] p-3.5">
                  <span className="text-[11px] font-medium uppercase tracking-[0.07em] text-slate-400">
                    Tabungan sIDRX
                  </span>
                  <div className="mt-2 font-mono text-base font-semibold text-blue-300 num-tabular">
                    {formatIDR(analysis.telemetry.vaults.sIdrxBalanceIDR)}
                  </div>
                  <p className="mt-2 font-mono text-[10px] text-slate-500">
                    Yield-Bearing Treasury Reserve
                  </p>
                </div>

                {/* 0.5% Tax Escrow */}
                <div className="rounded-md border border-[#1C2530] bg-[#0E131B] p-3.5">
                  <span className="text-[11px] font-medium uppercase tracking-[0.07em] text-slate-400">
                    Escrow Pajak 0,5%
                  </span>
                  <div className="mt-2 font-mono text-base font-semibold text-amber-300 num-tabular">
                    {formatIDR(analysis.telemetry.vaults.taxEscrowBalanceIDR)}
                  </div>
                  <p className="mt-2 font-mono text-[10px] text-slate-500">
                    Ring-Fenced PPh Final UMKM
                  </p>
                </div>

                {/* Credit Score & Utilization combined / stacked */}
                <div className="rounded-md border border-[#1C2530] bg-[#0E131B] p-3.5 sm:col-span-2 xl:col-span-1">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-medium uppercase tracking-[0.07em] text-slate-400">
                      Skor Kredit
                    </span>
                    <span className="font-mono text-[10px] text-slate-500 num-tabular">0–1000</span>
                  </div>
                  <div className="mt-1.5 flex items-baseline gap-1 font-mono num-tabular">
                    <span className="text-lg font-semibold text-white">
                      {analysis.telemetry.credit.creditScore}
                    </span>
                    <span className="text-xs text-slate-500">/ 1000</span>
                  </div>
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-sm bg-[#1A2330]">
                    <div
                      className="h-full bg-blue-400 transition-all duration-500"
                      style={{ width: `${creditScoreNormalizedPct}%` }}
                    />
                  </div>
                  <p className="mt-1.5 font-mono text-[10px] text-slate-500">
                    MerchantCreditLine Tier
                  </p>
                </div>
              </div>

              {/* Credit Line Utilization Detailed Bar */}
              <div className="flex flex-wrap items-center justify-between gap-4 rounded-md border border-[#1C2530] bg-[#0E131B] px-4 py-3">
                <div className="flex items-center gap-3">
                  <div className="rounded border border-[#243142] bg-[#121923] p-2 text-slate-300">
                    <Landmark className="h-4 w-4" />
                  </div>
                  <div>
                    <div className="text-[11px] font-medium uppercase tracking-[0.07em] text-slate-400">
                      MerchantCreditLine Utilization
                    </div>
                    <div className="mt-0.5 font-mono text-xs text-slate-300 num-tabular">
                      Active Debt:{' '}
                      <span className="font-semibold text-white">
                        {formatIDR(analysis.telemetry.credit.activeDebtIDR)}
                      </span>{' '}
                      <span className="text-slate-500">/</span> Ceiling:{' '}
                      <span className="text-slate-200">
                        {formatIDR(analysis.telemetry.credit.creditLimitIDR)}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex min-w-[220px] flex-1 items-center justify-end gap-3 sm:max-w-xs">
                  <div className="h-2 flex-1 overflow-hidden rounded-sm bg-[#19222E]">
                    <div
                      className={`h-full transition-all duration-500 ${
                        creditUtilPct >= 70
                          ? 'bg-red-400'
                          : creditUtilPct >= 45
                            ? 'bg-amber-400'
                            : 'bg-emerald-400'
                      }`}
                      style={{ width: `${Math.min(100, creditUtilPct)}%` }}
                    />
                  </div>
                  <span className="font-mono text-sm font-semibold text-white num-tabular">
                    {creditUtilPct.toFixed(1)}%
                  </span>
                </div>
              </div>

              {/* 2. COPILOT DECISION CARD */}
              {(() => {
                const actionMeta = getActionMeta(analysis.action);
                const stanceMeta = getStanceMeta(analysis.macroSentiment.stance);
                const ActionIcon = actionMeta.Icon;
                const StanceIcon = stanceMeta.Icon;

                return (
                  <div
                    className={`rounded-md border border-[#1C2530] border-l-4 ${actionMeta.borderAccent} bg-[#0E131B] p-5`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#1A222D] pb-3.5">
                      <div className="flex items-center gap-2">
                        <Sparkles className="h-4 w-4 text-emerald-400" />
                        <h2 className="text-xs font-semibold uppercase tracking-[0.1em] text-slate-200">
                          Autonomous Copilot Policy Decision
                        </h2>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {/* Macro Sentiment Badge */}
                        <span
                          className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 font-mono text-xs font-semibold ${stanceMeta.badgeClass}`}
                        >
                          <StanceIcon className="h-3.5 w-3.5" />
                          <span>MACRO: {stanceMeta.label}</span>
                          <span className="opacity-75 num-tabular">
                            ({Math.round(analysis.macroSentiment.confidence * 100)}%)
                          </span>
                        </span>

                        {/* Action Recommendation Badge */}
                        <span
                          className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 font-mono text-xs font-semibold ${actionMeta.badgeClass}`}
                        >
                          <ActionIcon className="h-3.5 w-3.5" />
                          <span>{actionMeta.label}</span>
                        </span>
                      </div>
                    </div>

                    <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-12">
                      {/* Risk Gauge & Factor Breakdown (4 cols) */}
                      <div className="flex flex-col gap-2.5 md:col-span-4">
                        <RiskScoreGauge score={analysis.riskScore} />

                        <div className="grid grid-cols-2 gap-1.5 rounded border border-[#1A222E] bg-[#0A0E14] p-2.5 font-mono text-[11px] num-tabular">
                          <div className="flex justify-between text-slate-400">
                            <span>Liquidity:</span>
                            <span className="text-slate-200">
                              +{analysis.metrics.liquidityRiskPoints}
                            </span>
                          </div>
                          <div className="flex justify-between text-slate-400">
                            <span>Credit:</span>
                            <span className="text-slate-200">
                              +{analysis.metrics.creditRiskPoints}
                            </span>
                          </div>
                          <div className="flex justify-between text-slate-400">
                            <span>Macro Adj:</span>
                            <span
                              className={
                                analysis.metrics.macroRiskAdjustment > 0
                                  ? 'text-red-300'
                                  : analysis.metrics.macroRiskAdjustment < 0
                                    ? 'text-emerald-300'
                                    : 'text-slate-200'
                              }
                            >
                              {analysis.metrics.macroRiskAdjustment > 0
                                ? `+${analysis.metrics.macroRiskAdjustment}`
                                : analysis.metrics.macroRiskAdjustment}
                            </span>
                          </div>
                          <div className="flex justify-between text-slate-400">
                            <span>7702 Gov:</span>
                            <span className="text-slate-200">
                              +{analysis.metrics.governanceRiskPoints}
                            </span>
                          </div>
                        </div>
                      </div>

                      {/* Cap Comparison & Rationale (8 cols) */}
                      <div className="flex flex-col justify-between gap-3.5 md:col-span-8">
                        {/* Current Cap vs Recommended Cap Comparison */}
                        <div className="grid grid-cols-1 items-center gap-3 rounded border border-[#1D2633] bg-[#090D12] p-3.5 sm:grid-cols-11">
                          <div className="sm:col-span-5">
                            <div className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
                              Current OpEx Cap
                            </div>
                            <div className="mt-1 font-mono text-base font-semibold text-slate-200 num-tabular">
                              {formatIDR(analysis.currentOpexCapIDR)}
                            </div>
                          </div>

                          <div className="flex items-center justify-center sm:col-span-1">
                            <ArrowRight className="h-4 w-4 text-slate-500" />
                          </div>

                          <div className="sm:col-span-5">
                            <div className="flex items-center justify-between">
                              <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">
                                Recommended Cap
                              </span>
                              <span
                                className={`font-mono text-[11px] font-semibold num-tabular ${
                                  capDeltaIDR > 0
                                    ? 'text-emerald-400'
                                    : capDeltaIDR < 0
                                      ? 'text-red-400'
                                      : 'text-amber-400'
                                }`}
                              >
                                {capDeltaIDR > 0 ? '+' : ''}
                                {capDeltaPct.toFixed(1)}%
                              </span>
                            </div>
                            <div className="mt-1 font-mono text-lg font-semibold text-white num-tabular">
                              {formatIDR(analysis.recommendedOpexCapIDR)}
                            </div>
                          </div>
                        </div>

                        {/* Rationale Block */}
                        <div className="rounded border border-[#1B2430] bg-[#0B1017] p-3.5">
                          <div className="mb-1.5 flex items-center justify-between">
                            <span className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-400">
                              Quantitative Policy Rationale
                            </span>
                            <span className="font-mono text-[10px] text-slate-500">
                              {actionMeta.caption}
                            </span>
                          </div>
                          <p className="text-xs leading-relaxed text-slate-200 num-tabular">
                            {analysis.rationale}
                          </p>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {/* 3. NON-CUSTODIAL EIP-712 POLICY SIGNER */}
              <div className="rounded-md border border-[#1C2530] bg-[#0E131B] p-5">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#1A222D] pb-3.5">
                  <div className="flex items-center gap-2.5">
                    <Lock className="h-4 w-4 text-emerald-400" />
                    <div>
                      <h2 className="text-xs font-semibold uppercase tracking-[0.1em] text-slate-200">
                        Non-Custodial EIP-712 Policy Signer
                      </h2>
                      <p className="text-[11px] text-slate-400">
                        Authorize <code className="text-slate-300">TreasuryPolicyUpdate</code> for
                        delegated EIP-7702 execution without surrendering private keys
                      </p>
                    </div>
                  </div>

                  {/* Signer Mode Switcher */}
                  <div className="flex items-center gap-1.5 rounded border border-[#1F2937] bg-[#090D12] p-1">
                    <button
                      type="button"
                      onClick={() => setSignerMode('browser_wallet')}
                      className={`flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition ${
                        signerMode === 'browser_wallet'
                          ? 'bg-blue-500/20 text-blue-200 border border-blue-500/40'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <Wallet className="h-3.5 w-3.5" />
                      <span>Browser Wallet</span>
                      {!walletDetected && (
                        <span className="font-mono text-[9px] text-slate-500">(N/A)</span>
                      )}
                    </button>

                    <button
                      type="button"
                      onClick={() => setSignerMode('demo_ephemeral')}
                      className={`flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition ${
                        signerMode === 'demo_ephemeral'
                          ? 'bg-emerald-500/20 text-emerald-200 border border-emerald-500/40'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      <span>Demo Ephemeral Signer</span>
                    </button>
                  </div>
                </div>

                {/* Summary Digest + Expandable EIP-712 TypedData Inspector */}
                <div className="mt-4 rounded border border-[#1B2430] bg-[#090D12]">
                  <button
                    type="button"
                    onClick={() => setIsTypedDataExpanded((prev) => !prev)}
                    className="flex w-full items-center justify-between px-3.5 py-2.5 text-left text-xs text-slate-300 transition hover:bg-[#0F151E]"
                  >
                    <div className="flex items-center gap-2">
                      <FileCode2 className="h-4 w-4 text-slate-400" />
                      <span className="font-mono font-medium">
                        eip712TypedData · {analysis.eip712TypedData.primaryType}
                      </span>
                      <span className="rounded border border-[#243040] bg-[#121922] px-1.5 py-0.5 font-mono text-[10px] text-slate-400 num-tabular">
                        nonce #{analysis.eip712TypedData.message.nonce}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 font-mono text-[11px] text-slate-400">
                      <span>{isTypedDataExpanded ? 'Hide JSON' : 'Inspect Payload'}</span>
                      {isTypedDataExpanded ? (
                        <ChevronDown className="h-4 w-4" />
                      ) : (
                        <ChevronRight className="h-4 w-4" />
                      )}
                    </div>
                  </button>

                  {isTypedDataExpanded && (
                    <div className="border-t border-[#1A222E] p-3.5">
                      <pre className="max-h-72 overflow-auto font-mono text-[11px] leading-relaxed text-emerald-200/90 num-tabular">
                        {JSON.stringify(analysis.eip712TypedData, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>

                {/* Mode explanation + Action Button */}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                  <div className="text-xs text-slate-400">
                    {signerMode === 'browser_wallet' ? (
                      walletDetected ? (
                        <span>
                          Signs via injected <code className="text-slate-300">window.ethereum</code>{' '}
                          (<code className="text-slate-300">eth_signTypedData_v4</code>) on Base
                          Sepolia.
                        </span>
                      ) : (
                        <span className="text-amber-300">
                          No browser wallet extension detected. Switch to{' '}
                          <button
                            type="button"
                            onClick={() => setSignerMode('demo_ephemeral')}
                            className="underline hover:text-amber-200"
                          >
                            Demo Ephemeral Signer
                          </button>{' '}
                          for instant cryptographic simulation.
                        </span>
                      )
                    ) : (
                      <span>
                        Generates an in-memory ephemeral keypair via{' '}
                        <code className="text-slate-300">viem/accounts</code> and signs{' '}
                        <code className="text-slate-300">eip712TypedData</code> client-side.
                      </span>
                    )}
                  </div>

                  <button
                    type="button"
                    disabled={isSigning || (signerMode === 'browser_wallet' && !walletDetected)}
                    onClick={() => void handleSignPolicy()}
                    className="inline-flex items-center gap-2 rounded border border-blue-400/40 bg-blue-500 px-4 py-2 text-xs font-semibold uppercase tracking-[0.07em] text-slate-950 transition hover:bg-blue-400 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {isSigning ? (
                      <>
                        <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                        <span>Awaiting Signature…</span>
                      </>
                    ) : (
                      <>
                        <ShieldCheck className="h-4 w-4" />
                        <span>Approve &amp; Sign Policy (EIP-712)</span>
                      </>
                    )}
                  </button>
                </div>

                {/* Sign Error */}
                {signError && (
                  <div className="mt-3.5 flex items-start gap-2 rounded border border-red-500/35 bg-red-500/10 p-3 text-xs text-red-200">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
                    <span>{signError}</span>
                  </div>
                )}

                {/* Signed Authorization Receipt */}
                {signatureReceipt && (
                  <div className="mt-4 rounded border border-emerald-500/40 bg-emerald-500/8 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-emerald-300">
                        <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        <span className="text-xs font-semibold uppercase tracking-[0.08em]">
                          Policy Authorized (Non-Custodial)
                        </span>
                      </div>
                      <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-200">
                        {signatureReceipt.mode === 'browser_wallet'
                          ? 'EIP-1193 WALLET SIGNATURE'
                          : 'VIEM EPHEMERAL ECDSA SIGNATURE'}
                      </span>
                    </div>

                    <div className="mt-3 grid grid-cols-1 gap-2 font-mono text-xs sm:grid-cols-2 num-tabular">
                      <div className="rounded border border-[#1B2A26] bg-[#080F0E] px-3 py-2">
                        <span className="block text-[10px] uppercase text-slate-500">
                          Signer Address
                        </span>
                        <span className="text-slate-200">{signatureReceipt.signerAddress}</span>
                      </div>
                      <div className="rounded border border-[#1B2A26] bg-[#080F0E] px-3 py-2">
                        <span className="block text-[10px] uppercase text-slate-500">
                          ECDSA Recovery Verified
                        </span>
                        <span className="text-emerald-300">
                          {signatureReceipt.recoveredAddress ?? signatureReceipt.signerAddress}
                        </span>
                      </div>
                    </div>

                    <div className="mt-2.5 rounded border border-[#1B2A26] bg-[#080F0E] p-3">
                      <div className="mb-1 flex items-center justify-between">
                        <span className="font-mono text-[10px] uppercase text-slate-500">
                          Cryptographic Signature (65-byte secp256k1)
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleCopySignature()}
                          className="inline-flex items-center gap-1 rounded border border-[#243531] bg-[#0F1A18] px-2 py-0.5 font-mono text-[10px] text-emerald-300 hover:border-emerald-500/40"
                        >
                          {copiedSig ? (
                            <>
                              <Check className="h-3 w-3" />
                              <span>Copied</span>
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              <span>Copy Hex</span>
                            </>
                          )}
                        </button>
                      </div>
                      <code className="block break-all font-mono text-[11px] leading-relaxed text-emerald-200 num-tabular">
                        {signatureReceipt.signature}
                      </code>
                    </div>

                    {/* Broadcast Gasless Tx CTA */}
                    <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3 border-t border-emerald-500/20 pt-3.5">
                      <div className="flex items-center gap-2 text-xs text-slate-300">
                        <Zap className="h-3.5 w-3.5 text-amber-300" />
                        <span>
                          Ready for gas-sponsored EIP-7702 execution via FastAPI Relayer (
                          <code className="text-emerald-200">0 ETH</code> merchant gas)
                        </span>
                      </div>

                      <button
                        type="button"
                        disabled={isBroadcasting || Boolean(executionReceipt)}
                        onClick={() => void handleBroadcastPolicy()}
                        className="inline-flex items-center gap-2 rounded border border-emerald-400/50 bg-emerald-500 px-4 py-2 text-xs font-semibold uppercase tracking-[0.07em] text-[#04120B] transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-55"
                      >
                        {isBroadcasting ? (
                          <>
                            <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                            <span>Broadcasting to Base Sepolia…</span>
                          </>
                        ) : executionReceipt ? (
                          <>
                            <Check className="h-3.5 w-3.5" />
                            <span>Broadcasted to Relayer</span>
                          </>
                        ) : (
                          <>
                            <Send className="h-3.5 w-3.5" />
                            <span>Broadcast Gasless Tx to Base Sepolia</span>
                          </>
                        )}
                      </button>
                    </div>

                    {broadcastError && (
                      <div className="mt-3 flex items-start gap-2 rounded border border-red-500/35 bg-red-500/10 p-3 text-xs text-red-200">
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
                        <span>{broadcastError}</span>
                      </div>
                    )}
                  </div>
                )}

                {/* On-Chain / Verified Relayer Settlement Receipt Card */}
                {executionReceipt && (
                  <div className="mt-4 rounded border border-blue-500/40 bg-[#0A121D] p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#182638] pb-3">
                      <div className="flex items-center gap-2 text-blue-200">
                        <ShieldCheck className="h-4 w-4 text-blue-400" />
                        <span className="text-xs font-semibold uppercase tracking-[0.09em]">
                          Base Sepolia Policy Settlement Receipt
                        </span>
                      </div>

                      <span
                        className={`rounded border px-2.5 py-0.5 font-mono text-[10px] font-semibold tracking-wider ${
                          executionReceipt.executionMode === 'onchain_live'
                            ? 'border-emerald-500/45 bg-emerald-500/15 text-emerald-300'
                            : 'border-blue-500/45 bg-blue-500/15 text-blue-200'
                        }`}
                      >
                        {executionReceipt.executionMode === 'onchain_live'
                          ? 'ON-CHAIN LIVE'
                          : 'RELAYER VERIFIED'}
                      </span>
                    </div>

                    <div className="mt-3 grid grid-cols-1 gap-2.5 font-mono text-xs sm:grid-cols-3 num-tabular">
                      <div className="rounded border border-[#19283A] bg-[#070C14] px-3 py-2.5">
                        <span className="block text-[10px] uppercase text-slate-500">
                          Applied OpEx Cap
                        </span>
                        <span className="mt-0.5 block text-sm font-semibold text-white">
                          {formatIDR(executionReceipt.appliedOpexCapIDR)}
                        </span>
                      </div>

                      <div className="rounded border border-[#19283A] bg-[#070C14] px-3 py-2.5">
                        <span className="block text-[10px] uppercase text-slate-500">
                          Gas Sponsorship
                        </span>
                        <span className="mt-0.5 block text-xs font-semibold text-emerald-300">
                          Gas Fee: 0 ETH (Sponsored by Relayer)
                        </span>
                      </div>

                      <div className="rounded border border-[#19283A] bg-[#070C14] px-3 py-2.5">
                        <span className="block text-[10px] uppercase text-slate-500">
                          Next Nonce
                        </span>
                        <span className="mt-0.5 block text-sm font-semibold text-blue-300">
                          #{executionReceipt.nextNonce}
                        </span>
                      </div>
                    </div>

                    <div className="mt-2.5 rounded border border-[#19283A] bg-[#070C14] p-3">
                      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-[10px] uppercase text-slate-500">
                          Transaction Hash (Base Sepolia 84532)
                        </span>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void handleCopyTxHash()}
                            className="inline-flex items-center gap-1 rounded border border-[#22354C] bg-[#0D1826] px-2 py-0.5 font-mono text-[10px] text-blue-200 hover:border-blue-400/50"
                          >
                            {copiedTx ? (
                              <>
                                <Check className="h-3 w-3" />
                                <span>Copied</span>
                              </>
                            ) : (
                              <>
                                <Copy className="h-3 w-3" />
                                <span>Copy Tx</span>
                              </>
                            )}
                          </button>

                          <a
                            href={executionReceipt.explorerUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded border border-blue-500/40 bg-blue-500/15 px-2.5 py-0.5 font-mono text-[10px] font-medium text-blue-200 transition hover:bg-blue-500/25"
                          >
                            <span>View on BaseScan</span>
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                      </div>
                      <code className="block break-all font-mono text-[11px] leading-relaxed text-blue-200 num-tabular">
                        {executionReceipt.txHash}
                      </code>
                    </div>

                    <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3">
                      <a
                        href={executionReceipt.explorerUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="font-mono text-[11px] text-blue-300 underline decoration-blue-500/40 underline-offset-2 hover:text-blue-200 break-all"
                      >
                        {executionReceipt.explorerUrl}
                      </a>

                      <button
                        type="button"
                        disabled={isAnalyzing}
                        onClick={() =>
                          void runTreasuryAnalysis(merchantAddress, macroHeadline, true)
                        }
                        className="inline-flex items-center gap-1.5 rounded border border-[#273B54] bg-[#101C2B] px-3 py-1.5 text-xs font-semibold text-slate-100 transition hover:border-blue-400/50 hover:bg-[#152438] disabled:opacity-50"
                      >
                        <RefreshCw className={`h-3.5 w-3.5 ${isAnalyzing ? 'animate-spin' : ''}`} />
                        <span>Refresh On-Chain Telemetry</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      </main>
    </div>
  );
}

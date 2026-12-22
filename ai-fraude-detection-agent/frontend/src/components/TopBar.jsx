import { Loader2, Network, Plane, ShieldAlert, Zap } from 'lucide-react'

const SCENARIOS = [
  {
    id: 1,
    label: 'Trigger Scenario 1: Unusual UPI Burst',
    short: 'Scenario 1',
    icon: Zap,
    tone: 'border-orange-500/35 bg-orange-500/10 text-orange-200 hover:bg-orange-500/20',
  },
  {
    id: 2,
    label: 'Trigger Scenario 2: Mule Network Ring',
    short: 'Scenario 2',
    icon: Network,
    tone: 'border-rose-500/35 bg-rose-500/10 text-rose-200 hover:bg-rose-500/20',
  },
  {
    id: 3,
    label: 'Trigger Scenario 3: Impossible Travel',
    short: 'Scenario 3',
    icon: Plane,
    tone: 'border-cyan-500/35 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20',
  },
]

const WS_BADGE = {
  live: {
    dot: 'bg-emerald-400 animate-pulse',
    text: 'text-emerald-300',
    border: 'border-emerald-500/35 bg-emerald-500/10',
    label: 'LIVE FEED',
  },
  connecting: {
    dot: 'bg-sky-400 animate-pulse',
    text: 'text-sky-300',
    border: 'border-sky-500/35 bg-sky-500/10',
    label: 'CONNECTING',
  },
  reconnecting: {
    dot: 'bg-amber-400 animate-pulse',
    text: 'text-amber-300',
    border: 'border-amber-500/35 bg-amber-500/10',
    label: 'RECONNECTING',
  },
}

export default function TopBar({ wsStatus, runningScenario, onTriggerScenario }) {
  const statusInfo = WS_BADGE[wsStatus] || WS_BADGE.connecting

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#080d18]/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1600px] flex-col gap-3 px-4 py-3.5 sm:px-6 xl:flex-row xl:items-center xl:justify-between">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-cyan-500/35 bg-gradient-to-br from-cyan-500/20 to-blue-600/20 shadow-lg shadow-cyan-950/40">
              <ShieldAlert className="h-5 w-5 text-cyan-300" />
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-slate-50 sm:text-lg">
                RiskPulse
              </h1>
              <p className="text-xs text-slate-400">
                Real-Time ML · NetworkX Graph · Google ADK Multi-Agent SOC
              </p>
            </div>
          </div>

          <div
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[11px] font-semibold tracking-wider ${statusInfo.border} ${statusInfo.text}`}
          >
            <span className={`h-2 w-2 rounded-full ${statusInfo.dot}`} />
            {statusInfo.label}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {SCENARIOS.map((s) => {
            const Icon = s.icon
            const isLoading = runningScenario === s.id
            const isDisabled = runningScenario !== null
            return (
              <button
                key={s.id}
                type="button"
                disabled={isDisabled}
                onClick={() => onTriggerScenario(s.id)}
                className={`inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-xs font-medium transition-colors disabled:opacity-55 ${s.tone}`}
                title={
                  isLoading
                    ? 'Running ML, NetworkX, and Google ADK investigation pipeline...'
                    : s.label
                }
              >
                {isLoading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Icon className="h-3.5 w-3.5" />
                )}
                <span>{isLoading ? `Running ${s.short}...` : s.label}</span>
              </button>
            )
          })}
        </div>
      </div>
    </header>
  )
}

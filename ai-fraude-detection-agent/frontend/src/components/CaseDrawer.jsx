import { useEffect, useState } from 'react'
import {
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Loader2,
  MapPin,
  Network,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  Smartphone,
  Sparkles,
  X,
} from 'lucide-react'
import ShapChart from './ShapChart'
import NetworkGraph from './NetworkGraph'
import {
  formatINR,
  formatStatusLabel,
  formatTimestamp,
  RISK_STYLES,
  STATUS_STYLES,
} from '../utils/format'

const ACTION_BUTTONS = [
  {
    decision: 'APPROVE',
    label: 'Approve',
    icon: ShieldCheck,
    style: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25',
  },
  {
    decision: 'HOLD',
    label: 'Temporary Hold',
    icon: Clock,
    style: 'border-amber-500/40 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25',
  },
  {
    decision: 'REQUEST_MFA',
    label: 'Request MFA',
    icon: Smartphone,
    style: 'border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25',
  },
  {
    decision: 'CONFIRM_FRAUD',
    label: 'Confirm Fraud',
    icon: ShieldOff,
    style: 'border-rose-500/45 bg-rose-500/20 text-rose-200 hover:bg-rose-500/30',
  },
  {
    decision: 'FALSE_POSITIVE',
    label: 'False Positive',
    icon: CheckCircle2,
    style: 'border-slate-600/70 bg-slate-800/70 text-slate-200 hover:bg-slate-700/80',
  },
]

const SPECIALIST_LABELS = {
  behavioral_findings: 'Behavioral Agent',
  geo_velocity_findings: 'Geo & Velocity Agent',
  network_findings: 'Network Graph Agent',
  policy_recommendation: 'Policy Agent',
}

export default function CaseDrawer({
  alertId,
  detail,
  loading,
  submittingAction,
  onClose,
  onSubmitAction,
}) {
  const [notes, setNotes] = useState('')
  const [showSpecialists, setShowSpecialists] = useState(false)

  useEffect(() => {
    setNotes('')
    setShowSpecialists(false)
  }, [alertId])

  useEffect(() => {
    if (!alertId) return undefined
    const handleKey = (e) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [alertId, onClose])

  if (!alertId) return null

  const riskStyle = RISK_STYLES[detail?.risk_level] || RISK_STYLES.HIGH
  const statusStyle = STATUS_STYLES[detail?.status] || STATUS_STYLES.OPEN
  const inv = detail?.investigation_report
  const geo = detail?.geo_velocity || {}
  const specialistEntries = Object.entries(detail?.specialist_findings || {}).filter(([, val]) => val)

  const handleAction = async (decision) => {
    const ok = await onSubmitAction(alertId, decision, notes)
    if (ok) setNotes('')
  }

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/60 backdrop-blur-[2px]">
      <div className="flex-1" onClick={onClose} aria-hidden="true" />
      <aside className="drawer-enter relative flex h-full w-full max-w-3xl flex-col border-l border-slate-800 bg-[#0a101d] shadow-2xl shadow-black">
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-800 px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-mono text-base font-semibold text-slate-50">
                Case Alert #{alertId}
              </h2>
              {detail && (
                <>
                  <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${riskStyle.badge}`}>
                    Score {Number(detail.risk_score).toFixed(1)} · {detail.risk_level}
                  </span>
                  <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${statusStyle}`}>
                    {formatStatusLabel(detail.status)}
                  </span>
                </>
              )}
            </div>
            {detail && (
              <p className="mt-1 text-xs text-slate-400">
                {detail.customer?.name} → <span className="font-mono text-slate-300">{detail.transaction?.receiver_id}</span>
                {' · '}
                <span className="font-mono text-slate-200">{formatINR(detail.transaction?.amount)}</span>
                {' · '}
                {detail.transaction?.city}
                {' · '}
                {formatTimestamp(detail.transaction?.timestamp)}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-800 p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            aria-label="Close investigation drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {loading || !detail ? (
            <div className="flex h-64 flex-col items-center justify-center gap-2 text-xs text-slate-400">
              <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
              Loading case details, SHAP chart, and NetworkX subgraph...
            </div>
          ) : (
            <>
              {/* Score & Geo Strip */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-800 bg-[#0d1526] p-3">
                  <p className="text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                    XGBoost Prob
                  </p>
                  <p className="mt-1 font-mono text-base font-semibold text-slate-100 tabular-nums">
                    {((detail.ml_score ?? 0) * 100).toFixed(1)}%
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#0d1526] p-3">
                  <p className="text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                    IF Anomaly
                  </p>
                  <p className="mt-1 font-mono text-base font-semibold text-slate-100 tabular-nums">
                    {((detail.anomaly_score ?? 0) * 100).toFixed(1)}%
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#0d1526] p-3">
                  <p className="text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                    Network Risk
                  </p>
                  <p className="mt-1 font-mono text-base font-semibold text-rose-300 tabular-nums">
                    {Number(detail.network_summary?.network_risk_score ?? 0).toFixed(0)} / 100
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#0d1526] p-3">
                  <p className="text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                    Travel Speed
                  </p>
                  <p
                    className={`mt-1 font-mono text-base font-semibold tabular-nums ${
                      geo.is_impossible_travel ? 'text-rose-400' : 'text-slate-100'
                    }`}
                  >
                    {Number(geo.travel_speed_kmh ?? 0).toFixed(0)} km/h
                  </p>
                </div>
              </div>

              {geo.is_impossible_travel && (
                <div className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                  <MapPin className="h-4 w-4 shrink-0 text-rose-400" />
                  <span>
                    <strong>Impossible Travel Detected:</strong> {geo.previous_city} →{' '}
                    {detail.transaction?.city} ({geo.distance_from_prev_km} km in{' '}
                    {geo.elapsed_minutes} min = {geo.travel_speed_kmh} km/h).
                  </span>
                </div>
              )}

              {/* 1. AI Investigation Report */}
              <section className="rounded-xl border border-cyan-500/25 bg-[#0d1526]/90 p-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-cyan-400" />
                    <h3 className="text-sm font-semibold text-slate-100">AI Investigation Report</h3>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {inv?.confidence_level && (
                      <span className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-slate-300">
                        Confidence: {inv.confidence_level}
                      </span>
                    )}
                    {detail.investigation_source && (
                      <span className="inline-flex items-center gap-1 rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[10px] text-cyan-300">
                        <Bot className="h-3 w-3" />
                        {detail.investigation_source}
                      </span>
                    )}
                  </div>
                </div>

                {inv ? (
                  <div className="space-y-3 text-xs leading-relaxed">
                    <div className="rounded-lg border border-slate-800 bg-[#090f1d] p-3">
                      <p className="text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
                        Executive Summary
                      </p>
                      <p className="mt-1 text-slate-200">{inv.executive_summary}</p>
                    </div>

                    <div className="rounded-lg border border-slate-800 bg-[#090f1d] p-3">
                      <p className="text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
                        Explainability Narrative
                      </p>
                      <p className="mt-1 text-slate-300">{inv.explainability_narrative}</p>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="rounded-lg border border-slate-800 bg-[#090f1d] p-3">
                        <p className="text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
                          Key Risk Indicators
                        </p>
                        <ul className="mt-1.5 list-disc space-y-1 pl-4 text-slate-300">
                          {(inv.key_risk_indicators || []).map((item, idx) => (
                            <li key={idx}>{item}</li>
                          ))}
                        </ul>
                      </div>
                      <div className="space-y-3">
                        <div className="rounded-lg border border-slate-800 bg-[#090f1d] p-3">
                          <p className="text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
                            Network Involvement
                          </p>
                          <p className="mt-1 text-slate-300">{inv.network_involvement}</p>
                        </div>
                        <div className="rounded-lg border border-orange-500/35 bg-orange-500/10 p-3">
                          <p className="text-[10px] font-semibold tracking-wider text-orange-300 uppercase">
                            Recommended Policy Action
                          </p>
                          <p className="mt-1 font-mono text-xs font-semibold text-orange-100">
                            {inv.recommended_action || detail.recommended_action}
                          </p>
                        </div>
                      </div>
                    </div>

                    {specialistEntries.length > 0 && (
                      <div className="rounded-lg border border-slate-800 bg-[#090f1d]">
                        <button
                          type="button"
                          onClick={() => setShowSpecialists((prev) => !prev)}
                          className="flex w-full items-center justify-between px-3 py-2 text-left text-[11px] font-medium text-slate-300 hover:bg-slate-800/40"
                        >
                          <span>Stage 1 Specialist Agent Findings ({specialistEntries.length})</span>
                          {showSpecialists ? (
                            <ChevronUp className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronDown className="h-3.5 w-3.5" />
                          )}
                        </button>
                        {showSpecialists && (
                          <div className="space-y-2 border-t border-slate-800 p-3">
                            {specialistEntries.map(([key, value]) => (
                              <div key={key} className="rounded-md bg-[#0d1526] p-2.5">
                                <p className="text-[10px] font-semibold tracking-wider text-cyan-300 uppercase">
                                  {SPECIALIST_LABELS[key] || key}
                                </p>
                                <p className="mt-1 whitespace-pre-wrap text-[11px] text-slate-300">
                                  {value}
                                </p>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="text-xs text-slate-500">
                    No AI InvestigationReport attached to this alert.
                  </p>
                )}
              </section>

              {/* 2. SHAP Feature Breakdown */}
              <section className="rounded-xl border border-slate-800 bg-[#0d1526]/90 p-4">
                <div className="mb-2 flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-rose-400" />
                  <h3 className="text-sm font-semibold text-slate-100">SHAP Feature Breakdown</h3>
                </div>
                <ShapChart factors={detail.shap_factors || []} />
              </section>

              {/* 3. Interactive Fraud Network Graph */}
              <section className="rounded-xl border border-slate-800 bg-[#0d1526]/90 p-4">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Network className="h-4 w-4 text-amber-400" />
                    <h3 className="text-sm font-semibold text-slate-100">
                      Interactive Fraud Network Graph
                    </h3>
                  </div>
                  <span className="font-mono text-[11px] text-slate-400">
                    {detail.network_summary?.nodes?.length || 0} nodes ·{' '}
                    {detail.network_summary?.edges?.length || 0} edges
                  </span>
                </div>
                <NetworkGraph networkSummary={detail.network_summary} />
              </section>

              {/* Audit history */}
              {detail.feedbacks?.length > 0 && (
                <section className="rounded-xl border border-slate-800 bg-[#0d1526]/90 p-4">
                  <h3 className="mb-2 text-xs font-semibold tracking-wider text-slate-400 uppercase">
                    Analyst Review History
                  </h3>
                  <div className="space-y-2">
                    {detail.feedbacks.map((fb) => (
                      <div
                        key={fb.id}
                        className="rounded-lg border border-slate-800 bg-[#090f1d] px-3 py-2 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-slate-200">
                            {formatStatusLabel(fb.decision)}
                          </span>
                          <span className="font-mono text-[10px] text-slate-500">
                            {formatTimestamp(fb.reviewed_at)}
                          </span>
                        </div>
                        {fb.notes && <p className="mt-1 text-slate-400">{fb.notes}</p>}
                      </div>
                    ))}
                  </div>
                </section>
              )}
            </>
          )}
        </div>

        {/* 4. Analyst Action Bar */}
        <div className="border-t border-slate-800 bg-[#080d18] px-5 py-3.5">
          <label className="mb-1.5 block text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
            Analyst Decision &amp; Notes
          </label>
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={2}
            placeholder="Optional investigation notes saved to PostgreSQL analyst_feedback..."
            className="mb-3 w-full resize-none rounded-lg border border-slate-800 bg-[#0d1526] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 outline-none focus:border-cyan-500/50"
          />
          <div className="flex flex-wrap gap-2">
            {ACTION_BUTTONS.map((btn) => {
              const Icon = btn.icon
              const isSubmitting = submittingAction === btn.decision
              return (
                <button
                  key={btn.decision}
                  type="button"
                  disabled={!detail || submittingAction !== null}
                  onClick={() => handleAction(btn.decision)}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-50 ${btn.style}`}
                >
                  {isSubmitting ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Icon className="h-3.5 w-3.5" />
                  )}
                  {btn.label}
                </button>
              )
            })}
          </div>
        </div>
      </aside>
    </div>
  )
}

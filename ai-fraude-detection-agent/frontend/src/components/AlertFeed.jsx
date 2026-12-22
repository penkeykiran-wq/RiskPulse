import { RefreshCw, Smartphone, ShieldCheck, ShieldX } from 'lucide-react'
import {
  formatINR,
  formatStatusLabel,
  formatTimestamp,
  RISK_STYLES,
  STATUS_STYLES,
} from '../utils/format'

const RISK_FILTERS = ['ALL', 'CRITICAL', 'HIGH', 'MEDIUM']
const STATUS_FILTERS = ['ALL', 'OPEN', 'IN_REVIEW', 'CONFIRMED_FRAUD', 'FALSE_POSITIVE', 'RESOLVED']

export default function AlertFeed({
  alerts,
  loading,
  riskFilter,
  statusFilter,
  selectedAlertId,
  flashedIds,
  onRiskFilterChange,
  onStatusFilterChange,
  onSelectAlert,
  onRefresh,
}) {
  return (
    <section className="rounded-xl border border-slate-800/80 bg-[#0d1322]/90 shadow-lg shadow-black/20">
      <div className="flex flex-col gap-3 border-b border-slate-800/80 p-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">Live Transaction Alert Feed</h2>
          <p className="text-xs text-slate-400">
            Click any alert to open the AI Investigation Report, SHAP breakdown, and Network Graph.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-[#080d18] p-1">
            {RISK_FILTERS.map((level) => {
              const active = riskFilter === level
              return (
                <button
                  key={level}
                  type="button"
                  onClick={() => onRiskFilterChange(level)}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    active
                      ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
                      : 'text-slate-400 hover:bg-slate-800/80 hover:text-slate-200'
                  }`}
                >
                  {level}
                </button>
              )
            })}
          </div>

          <select
            value={statusFilter}
            onChange={(e) => onStatusFilterChange(e.target.value)}
            className="rounded-lg border border-slate-800 bg-[#080d18] px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-cyan-500/50"
            aria-label="Filter alerts by status"
          >
            {STATUS_FILTERS.map((st) => (
              <option key={st} value={st}>
                {st === 'ALL' ? 'Status: ALL' : formatStatusLabel(st)}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-[#080d18] px-2.5 py-1.5 text-xs text-slate-300 transition-colors hover:border-slate-700 hover:text-white"
            title="Refresh alerts"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-left text-xs">
          <thead className="border-b border-slate-800/80 bg-[#090e1a] text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
            <tr>
              <th className="px-4 py-3">Risk</th>
              <th className="px-4 py-3">Alert / Txn</th>
              <th className="px-4 py-3">Customer → Receiver</th>
              <th className="px-4 py-3 text-right">Amount</th>
              <th className="px-4 py-3">City</th>
              <th className="px-4 py-3">Device</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Timestamp</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60">
            {loading && alerts.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-12 text-center text-slate-500">
                  Loading alerts from PostgreSQL...
                </td>
              </tr>
            ) : alerts.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-12 text-center text-slate-500">
                  No alerts match the selected filters. Trigger a demo scenario above to create one.
                </td>
              </tr>
            ) : (
              alerts.map((alert) => {
                const riskStyle = RISK_STYLES[alert.risk_level] || RISK_STYLES.LOW
                const statusStyle = STATUS_STYLES[alert.status] || STATUS_STYLES.OPEN
                const isSelected = selectedAlertId === alert.id
                const isFlashed = flashedIds.has(alert.id)
                return (
                  <tr
                    key={alert.id}
                    onClick={() => onSelectAlert(alert.id)}
                    className={`cursor-pointer transition-colors hover:bg-slate-800/50 ${
                      isSelected ? 'bg-cyan-500/10' : ''
                    } ${isFlashed ? 'row-flash' : ''}`}
                  >
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-mono text-[11px] font-semibold tabular-nums ${riskStyle.badge}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${riskStyle.dot}`} />
                        {Number(alert.risk_score).toFixed(1)} · {alert.risk_level}
                      </span>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap font-mono text-slate-300 tabular-nums">
                      <div>#{alert.id}</div>
                      <div className="text-[10px] text-slate-500">txn {alert.transaction_id}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-medium text-slate-100">{alert.customer_name}</div>
                      <div className="max-w-[200px] truncate font-mono text-[11px] text-slate-400">
                        → {alert.receiver_id}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap font-mono font-semibold text-slate-100 tabular-nums">
                      {formatINR(alert.amount)}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-slate-300">{alert.city}</td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      {alert.is_new_device ? (
                        <span className="inline-flex items-center gap-1 rounded-md border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                          <ShieldX className="h-3 w-3" />
                          New Device
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                          <ShieldCheck className="h-3 w-3" />
                          Known
                        </span>
                      )}
                      {alert.device_id && (
                        <div className="mt-0.5 flex items-center gap-1 font-mono text-[10px] text-slate-500">
                          <Smartphone className="h-2.5 w-2.5" />
                          <span className="max-w-[110px] truncate">{alert.device_id}</span>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-[10px] font-semibold tracking-wide ${statusStyle}`}
                      >
                        {formatStatusLabel(alert.status)}
                      </span>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap font-mono text-[11px] text-slate-400 tabular-nums">
                      {formatTimestamp(alert.created_at)}
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}

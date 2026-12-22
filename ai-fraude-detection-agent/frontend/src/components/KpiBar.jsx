import { Activity, AlertTriangle, Gauge, ShieldCheck } from 'lucide-react'

export default function KpiBar({ stats, loading }) {
  const cards = [
    {
      label: 'Total Monitored Transactions',
      value: loading ? '—' : stats.total_transactions.toLocaleString('en-IN'),
      sub: `${stats.total_alerts} alert(s) escalated`,
      icon: Activity,
      accent: 'text-cyan-300 bg-cyan-500/10 border-cyan-500/25',
    },
    {
      label: 'Active High / Critical Alerts',
      value: loading ? '—' : stats.active_high_critical_alerts.toLocaleString('en-IN'),
      sub: 'OPEN or IN REVIEW',
      icon: AlertTriangle,
      accent: 'text-orange-300 bg-orange-500/10 border-orange-500/25',
    },
    {
      label: 'Confirmed Fraud Cases',
      value: loading ? '—' : stats.confirmed_fraud_cases.toLocaleString('en-IN'),
      sub: 'Analyst verified outcomes',
      icon: ShieldCheck,
      accent: 'text-rose-300 bg-rose-500/10 border-rose-500/25',
    },
    {
      label: 'Average Risk Score',
      value: loading ? '—' : `${Number(stats.avg_risk_score || 0).toFixed(1)}`,
      sub: 'Scale: 0 – 100',
      icon: Gauge,
      accent: 'text-emerald-300 bg-emerald-500/10 border-emerald-500/25',
    },
  ]

  return (
    <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {cards.map((card) => {
        const Icon = card.icon
        return (
          <div
            key={card.label}
            className="rounded-xl border border-slate-800/80 bg-[#0d1322]/90 p-4 shadow-lg shadow-black/20"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-medium text-slate-400">{card.label}</p>
                <p className="mt-2 font-mono text-2xl font-semibold tracking-tight text-slate-50 tabular-nums">
                  {card.value}
                </p>
                <p className="mt-1 text-[11px] text-slate-500">{card.sub}</p>
              </div>
              <div className={`flex h-9 w-9 items-center justify-center rounded-lg border ${card.accent}`}>
                <Icon className="h-4 w-4" />
              </div>
            </div>
          </div>
        )
      })}
    </section>
  )
}

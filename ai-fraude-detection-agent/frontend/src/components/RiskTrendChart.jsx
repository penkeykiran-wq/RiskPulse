import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { TrendingUp } from 'lucide-react'
import { formatINR, formatShortTime } from '../utils/format'

function TrendTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const pt = payload[0].payload
  return (
    <div className="rounded-lg border border-slate-700 bg-[#0b1220] px-3 py-2 text-xs shadow-xl">
      <p className="font-mono font-semibold text-slate-100">
        Alert #{pt.id} · Score {pt.risk_score.toFixed(1)} ({pt.risk_level})
      </p>
      <p className="mt-0.5 text-slate-400">
        {pt.customer_name} · {formatINR(pt.amount)} · {pt.city}
      </p>
    </div>
  )
}

export default function RiskTrendChart({ alerts }) {
  const data = [...alerts]
    .sort((a, b) => new Date(a.created_at) - new Date(b.created_at))
    .slice(-24)
    .map((a) => ({
      ...a,
      label: `#${a.id} ${formatShortTime(a.created_at)}`,
    }))

  return (
    <div className="rounded-xl border border-slate-800/80 bg-[#0d1322]/90 p-4 shadow-lg shadow-black/20">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <TrendingUp className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-semibold text-slate-100">Alert Risk Score Trend</h2>
        </div>
        <div className="flex items-center gap-3 text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-3 bg-orange-400" /> HIGH (60)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-3 bg-rose-400" /> CRITICAL (85)
          </span>
        </div>
      </div>

      {data.length === 0 ? (
        <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-500">
          No alerts yet — trigger a demo scenario to populate the live risk trend.
        </div>
      ) : (
        <div className="h-40 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
              <defs>
                <linearGradient id="riskFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#38bdf8" stopOpacity={0.35} />
                  <stop offset="95%" stopColor="#38bdf8" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="label"
                tick={{ fill: '#64748b', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                domain={[0, 100]}
                tick={{ fill: '#64748b', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip content={<TrendTooltip />} />
              <ReferenceLine y={60} stroke="#fb923c" strokeDasharray="4 4" strokeOpacity={0.7} />
              <ReferenceLine y={85} stroke="#fb7185" strokeDasharray="4 4" strokeOpacity={0.7} />
              <Area
                type="monotone"
                dataKey="risk_score"
                stroke="#38bdf8"
                strokeWidth={2}
                fill="url(#riskFill)"
                activeDot={{ r: 5, fill: '#38bdf8', stroke: '#0f172a', strokeWidth: 2 }}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}

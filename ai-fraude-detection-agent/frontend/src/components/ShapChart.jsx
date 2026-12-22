import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { formatFeatureLabel, formatFeatureValue } from '../utils/format'

function ShapTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const item = payload[0].payload
  const increases = item.shap_value >= 0
  return (
    <div className="rounded-lg border border-slate-700 bg-[#0b1220] px-3 py-2 text-xs shadow-xl">
      <p className="font-semibold text-slate-100">{item.label}</p>
      <p className="mt-0.5 text-slate-400">
        Value: <span className="font-mono text-slate-200">{item.formattedValue}</span>
      </p>
      <p className={`mt-0.5 font-mono font-semibold ${increases ? 'text-rose-400' : 'text-emerald-400'}`}>
        SHAP: {item.shap_value >= 0 ? '+' : ''}
        {item.shap_value.toFixed(3)} ({increases ? 'pushes risk up' : 'reduces risk'})
      </p>
    </div>
  )
}

export default function ShapChart({ factors = [] }) {
  if (!factors.length) {
    return (
      <div className="flex h-40 items-center justify-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-500">
        No SHAP feature attributions available for this alert.
      </div>
    )
  }

  const data = factors.map((f) => ({
    ...f,
    label: formatFeatureLabel(f.feature),
    formattedValue: formatFeatureValue(f.feature, f.value),
  }))

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-end gap-4 text-[11px] text-slate-400">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm bg-rose-500" /> Increases risk (+)
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-sm bg-emerald-500" /> Reduces risk (−)
        </span>
      </div>
      <div className="h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 20, left: 10, bottom: 4 }}>
            <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" horizontal={false} />
            <XAxis
              type="number"
              tick={{ fill: '#94a3b8', fontSize: 10 }}
              axisLine={{ stroke: '#334155' }}
              tickLine={false}
            />
            <YAxis
              type="category"
              dataKey="label"
              width={142}
              tick={{ fill: '#cbd5e1', fontSize: 11 }}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip content={<ShapTooltip />} cursor={{ fill: 'rgba(148, 163, 184, 0.08)' }} />
            <ReferenceLine x={0} stroke="#64748b" strokeWidth={1.2} />
            <Bar dataKey="shap_value" radius={[4, 4, 4, 4]} barSize={18}>
              {data.map((entry) => (
                <Cell
                  key={entry.feature}
                  fill={entry.shap_value >= 0 ? '#f43f5e' : '#10b981'}
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}

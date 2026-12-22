const inrFormatter = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
})

const inrPreciseFormatter = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 2,
})

export function formatINR(amount, precise = false) {
  const num = Number(amount ?? 0)
  if (Number.isNaN(num)) return '₹0'
  return precise ? inrPreciseFormatter.format(num) : inrFormatter.format(num)
}

export function formatTimestamp(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
}

export function formatShortTime(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString('en-IN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export const RISK_STYLES = {
  CRITICAL: {
    badge: 'bg-rose-500/15 text-rose-300 border border-rose-500/40',
    dot: 'bg-rose-400',
    text: 'text-rose-400',
    ring: 'border-rose-500/50',
  },
  HIGH: {
    badge: 'bg-orange-500/15 text-orange-300 border border-orange-500/40',
    dot: 'bg-orange-400',
    text: 'text-orange-400',
    ring: 'border-orange-500/50',
  },
  MEDIUM: {
    badge: 'bg-amber-500/15 text-amber-300 border border-amber-500/40',
    dot: 'bg-amber-400',
    text: 'text-amber-400',
    ring: 'border-amber-500/50',
  },
  LOW: {
    badge: 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/40',
    dot: 'bg-emerald-400',
    text: 'text-emerald-400',
    ring: 'border-emerald-500/50',
  },
}

export const STATUS_STYLES = {
  OPEN: 'bg-sky-500/15 text-sky-300 border border-sky-500/35',
  IN_REVIEW: 'bg-amber-500/15 text-amber-300 border border-amber-500/35',
  CONFIRMED_FRAUD: 'bg-rose-500/20 text-rose-300 border border-rose-500/45',
  FALSE_POSITIVE: 'bg-slate-500/20 text-slate-300 border border-slate-500/40',
  RESOLVED: 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/35',
}

export function formatStatusLabel(status) {
  return String(status || 'OPEN').replace(/_/g, ' ')
}

const FEATURE_LABELS = {
  amount: 'Transaction Amount (₹)',
  amount_to_avg_ratio: 'Amount / Avg Ratio',
  txn_count_10m: 'Txns in Last 10m',
  txn_count_1h: 'Txns in Last 1h',
  is_new_device: 'New Device Flag',
  distance_from_home_km: 'Distance from Home (km)',
  travel_speed_kmh: 'Travel Speed (km/h)',
  failed_attempts_10m: 'Failed Attempts (10m)',
  hour_of_day: 'Hour of Day (IST)',
}

export function formatFeatureLabel(name) {
  return FEATURE_LABELS[name] || String(name).replace(/_/g, ' ')
}

export function formatFeatureValue(name, value) {
  const num = Number(value)
  if (Number.isNaN(num)) return String(value)
  if (name === 'amount') return formatINR(num, false)
  if (name === 'amount_to_avg_ratio') return `${num.toFixed(2)}×`
  if (name === 'distance_from_home_km') return `${num.toFixed(1)} km`
  if (name === 'travel_speed_kmh') return `${num.toFixed(0)} km/h`
  if (name === 'is_new_device') return num >= 1 ? 'Yes (1)' : 'No (0)'
  if (name === 'hour_of_day') return `${String(Math.round(num)).padStart(2, '0')}:00`
  return String(Math.round(num * 100) / 100)
}

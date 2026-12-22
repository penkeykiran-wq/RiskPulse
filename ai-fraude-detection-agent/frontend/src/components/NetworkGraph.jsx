import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import ForceGraph2D from 'react-force-graph-2d'
import { Maximize2 } from 'lucide-react'
import { formatINR } from '../utils/format'

const NODE_COLORS = {
  hub: '#f43f5e',
  account: '#38bdf8',
  sharedDevice: '#f59e0b',
  device: '#a78bfa',
  phone: '#10b981',
}

function getNodeRole(node, hubSet, sharedDeviceSet) {
  if (node.type === 'Account') {
    return hubSet.has(node.id) ? 'hub' : 'account'
  }
  if (node.type === 'Device') {
    return sharedDeviceSet.has(node.device_id) || sharedDeviceSet.has(node.id)
      ? 'sharedDevice'
      : 'device'
  }
  if (node.type === 'Phone') return 'phone'
  return 'account'
}

export default function NetworkGraph({ networkSummary }) {
  const containerRef = useRef(null)
  const fgRef = useRef(null)
  const [size, setSize] = useState({ width: 520, height: 300 })

  useEffect(() => {
    const el = containerRef.current
    if (!el) return undefined
    const updateSize = () => {
      const rect = el.getBoundingClientRect()
      if (rect.width > 0) {
        setSize({ width: Math.floor(rect.width), height: 310 })
      }
    }
    updateSize()
    const observer = new ResizeObserver(updateSize)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const { graphData, hubSet, sharedDeviceSet } = useMemo(() => {
    const patterns = networkSummary?.detected_patterns || []
    const hubs = new Set()
    const sharedDevs = new Set()

    for (const p of patterns) {
      if (p.hub_account) hubs.add(p.hub_account)
      if (p.type === 'SHARED_DEVICE_CLUSTER' && p.device_id) {
        sharedDevs.add(p.device_id)
        sharedDevs.add(`device:${p.device_id}`)
      }
    }

    // Clone node and link objects because D3 force simulation mutates them in place.
    const nodes = (networkSummary?.nodes || []).map((n) => ({ ...n }))
    const links = (networkSummary?.edges || []).map((e) => ({
      ...e,
      source: e.source,
      target: e.target,
    }))

    return { graphData: { nodes, links }, hubSet: hubs, sharedDeviceSet: sharedDevs }
  }, [networkSummary])

  const fitGraph = useCallback(() => {
    if (fgRef.current && graphData.nodes.length > 0) {
      fgRef.current.zoomToFit(350, 48)
    }
  }, [graphData.nodes.length])

  useEffect(() => {
    const timer = setTimeout(fitGraph, 450)
    return () => clearTimeout(timer)
  }, [fitGraph, graphData])

  const nodeCanvasObject = useCallback(
    (node, ctx, globalScale) => {
      const role = getNodeRole(node, hubSet, sharedDeviceSet)
      const color = NODE_COLORS[role]
      const radius = role === 'hub' ? 8.5 : role === 'sharedDevice' ? 6.8 : 5.5
      const x = node.x ?? 0
      const y = node.y ?? 0

      if (role === 'hub' || role === 'sharedDevice') {
        ctx.beginPath()
        ctx.arc(x, y, radius + 4.5, 0, Math.PI * 2, false)
        ctx.fillStyle = role === 'hub' ? 'rgba(244, 63, 94, 0.24)' : 'rgba(245, 158, 11, 0.22)'
        ctx.fill()
      }

      ctx.beginPath()
      if (role === 'sharedDevice' || role === 'device') {
        const s = radius * 1.65
        ctx.roundRect(x - s / 2, y - s / 2, s, s, 2.5)
      } else if (role === 'phone') {
        const d = radius * 1.25
        ctx.moveTo(x, y - d)
        ctx.lineTo(x + d, y)
        ctx.lineTo(x, y + d)
        ctx.lineTo(x - d, y)
        ctx.closePath()
      } else {
        ctx.arc(x, y, radius, 0, Math.PI * 2, false)
      }
      ctx.fillStyle = color
      ctx.fill()
      ctx.lineWidth = 1.4
      ctx.strokeStyle = '#090e1a'
      ctx.stroke()

      const rawLabel = String(node.label || node.id || '')
      const label = rawLabel.length > 20 ? `${rawLabel.slice(0, 18)}…` : rawLabel
      const fontSize = Math.max(10 / globalScale, 3.2)
      ctx.font = `500 ${fontSize}px Inter, system-ui, sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'top'
      ctx.fillStyle = role === 'hub' ? '#fecdd3' : '#cbd5e1'
      ctx.fillText(label, x, y + radius + 2.5)
    },
    [hubSet, sharedDeviceSet],
  )

  if (!graphData.nodes.length) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-500">
        No graph nodes returned for this alert.
      </div>
    )
  }

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-500" /> Hub / Mule Account
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-sky-400" /> Account
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm bg-amber-500" /> Shared Device
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm bg-violet-400" /> Device
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rotate-45 bg-emerald-500" /> Phone
          </span>
        </div>

        <button
          type="button"
          onClick={fitGraph}
          className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-slate-900 px-2 py-1 text-[10px] font-medium text-slate-300 hover:bg-slate-800"
        >
          <Maximize2 className="h-3 w-3" /> Fit
        </button>
      </div>

      <div
        ref={containerRef}
        className="relative overflow-hidden rounded-lg border border-slate-800 bg-[#070c16]"
        style={{ height: 310 }}
      >
        <ForceGraph2D
          ref={fgRef}
          width={size.width}
          height={size.height}
          graphData={graphData}
          backgroundColor="#070c16"
          nodeCanvasObject={nodeCanvasObject}
          nodeLabel={(n) => {
            const role = getNodeRole(n, hubSet, sharedDeviceSet)
            const roleLabel =
              role === 'hub'
                ? 'Hub / Mule Account'
                : role === 'sharedDevice'
                  ? 'Shared Device'
                  : n.type
            return `${roleLabel}: ${n.label || n.id}`
          }}
          linkLabel={(l) => {
            if (l.type === 'TRANSFERRED_TO') {
              return `TRANSFERRED_TO · ${l.txn_count || 1} txn(s) · ${formatINR(l.total_amount || 0)}`
            }
            return l.type || 'LINK'
          }}
          linkColor={(l) => {
            if (l.type === 'TRANSFERRED_TO') return 'rgba(244, 63, 94, 0.72)'
            if (l.type === 'USED_DEVICE') return 'rgba(245, 158, 11, 0.58)'
            return 'rgba(16, 185, 129, 0.55)'
          }}
          linkWidth={(l) => (l.type === 'TRANSFERRED_TO' ? 1.8 : 1.2)}
          linkDirectionalArrowLength={6}
          linkDirectionalArrowRelPos={0.92}
          linkDirectionalArrowColor={(l) =>
            l.type === 'TRANSFERRED_TO' ? '#fb7185' : l.type === 'USED_DEVICE' ? '#fbbf24' : '#34d399'
          }
          cooldownTicks={90}
          d3VelocityDecay={0.35}
        />
      </div>

      {networkSummary?.detected_patterns?.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {networkSummary.detected_patterns.map((p, idx) => (
            <span
              key={`${p.type}-${idx}`}
              className="rounded-md border border-rose-500/35 bg-rose-500/10 px-2 py-1 text-[11px] font-medium text-rose-200"
            >
              {p.type}
              {p.distinct_senders ? ` · ${p.distinct_senders} senders` : ''}
              {p.account_count ? ` · ${p.account_count} accounts` : ''}
              {p.total_amount ? ` · ${formatINR(p.total_amount)}` : ''}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

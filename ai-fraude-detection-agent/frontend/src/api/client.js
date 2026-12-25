const API_BASE = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/+$/, '')
const DERIVED_WS_URL = `${API_BASE.replace(/^https:/i, 'wss:').replace(/^http:/i, 'ws:')}/ws/alerts`
const WS_URL = import.meta.env.VITE_WS_URL || DERIVED_WS_URL
const POLL_FALLBACK_INTERVAL_MS = 4000

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  })

  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const data = await response.json()
      if (data?.detail) {
        detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)
      }
    } catch {
      // keep default HTTP status text
    }
    throw new Error(detail)
  }

  return response.json()
}

export function fetchStats() {
  return request('/api/stats')
}

export function fetchAlerts({ riskLevel = 'ALL', status = 'ALL', limit = 100 } = {}) {
  const params = new URLSearchParams()
  if (riskLevel && riskLevel !== 'ALL') params.set('risk_level', riskLevel)
  if (status && status !== 'ALL') params.set('status', status)
  params.set('limit', String(limit))
  return request(`/api/alerts?${params.toString()}`)
}

export function fetchAlertDetail(alertId) {
  return request(`/api/alerts/${alertId}`)
}

export function submitAlertAction(alertId, decision, notes = '') {
  return request(`/api/alerts/${alertId}/action`, {
    method: 'POST',
    body: JSON.stringify({
      decision,
      notes: notes.trim() || null,
    }),
  })
}

export function triggerDemoScenario(scenarioNumber) {
  return request(`/api/demo/scenario-${scenarioNumber}`, {
    method: 'POST',
  })
}

export function createAlertsSocket({ onMessage, onStatusChange, onPollAlerts, getFilters }) {
  let ws = null
  let closedByCaller = false
  let retryAttempt = 0
  let reconnectTimer = null
  let pingTimer = null
  let pollTimer = null

  const clearWsTimers = () => {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (pingTimer) {
      clearInterval(pingTimer)
      pingTimer = null
    }
  }

  const stopPollingFallback = () => {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  const startPollingFallback = () => {
    if (closedByCaller || pollTimer || !onPollAlerts) return
    pollTimer = setInterval(async () => {
      if (closedByCaller) return
      try {
        const filters = getFilters ? getFilters() : {}
        const alerts = await fetchAlerts(filters)
        if (!closedByCaller) {
          onPollAlerts(alerts)
        }
      } catch {
        // ignore transient poll failures while offline/reconnecting
      }
    }, POLL_FALLBACK_INTERVAL_MS)
  }

  const connect = () => {
    if (closedByCaller) return
    onStatusChange?.(retryAttempt === 0 ? 'connecting' : 'reconnecting')

    try {
      ws = new WebSocket(WS_URL)
    } catch {
      startPollingFallback()
      scheduleReconnect()
      return
    }

    ws.onopen = () => {
      if (closedByCaller) {
        ws?.close()
        return
      }
      retryAttempt = 0
      stopPollingFallback()
      onStatusChange?.('live')
      pingTimer = setInterval(() => {
        if (ws?.readyState === WebSocket.OPEN) {
          ws.send('ping')
        }
      }, 25000)
    }

    ws.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data)
        onMessage?.(payload)
      } catch {
        // ignore non-JSON frames
      }
    }

    ws.onerror = () => {
      // let onclose drive reconnection + fallback polling cleanly
    }

    ws.onclose = () => {
      clearWsTimers()
      if (closedByCaller) return
      startPollingFallback()
      scheduleReconnect()
    }
  }

  const scheduleReconnect = () => {
    if (closedByCaller) return
    onStatusChange?.('reconnecting')
    const delay = Math.min(1000 * 2 ** retryAttempt, 10000)
    retryAttempt += 1
    reconnectTimer = setTimeout(connect, delay)
  }

  connect()

  return () => {
    closedByCaller = true
    clearWsTimers()
    stopPollingFallback()
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      ws.onopen = null
      ws.onclose = null
      ws.onerror = null
      ws.onmessage = null
      if (ws.readyState === WebSocket.OPEN) {
        ws.close()
      }
    }
  }
}

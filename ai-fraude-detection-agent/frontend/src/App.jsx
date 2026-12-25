import { useCallback, useEffect, useRef, useState } from 'react'
import {
  createAlertsSocket,
  fetchAlertDetail,
  fetchAlerts,
  fetchStats,
  submitAlertAction,
  triggerDemoScenario,
} from './api/client'
import TopBar from './components/TopBar'
import KpiBar from './components/KpiBar'
import RiskTrendChart from './components/RiskTrendChart'
import AlertFeed from './components/AlertFeed'
import CaseDrawer from './components/CaseDrawer'
import ToastStack from './components/ToastStack'

const EMPTY_STATS = {
  total_transactions: 0,
  total_alerts: 0,
  active_high_critical_alerts: 0,
  confirmed_fraud_cases: 0,
  avg_risk_score: 0,
}

export default function App() {
  const [stats, setStats] = useState(EMPTY_STATS)
  const [alerts, setAlerts] = useState([])
  const [loadingFeed, setLoadingFeed] = useState(true)
  const [riskFilter, setRiskFilter] = useState('ALL')
  const [statusFilter, setStatusFilter] = useState('ALL')
  const [wsStatus, setWsStatus] = useState('connecting')
  const [runningScenario, setRunningScenario] = useState(null)

  const [selectedAlertId, setSelectedAlertId] = useState(null)
  const [alertDetail, setAlertDetail] = useState(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [submittingAction, setSubmittingAction] = useState(null)

  const [flashedIds, setFlashedIds] = useState(() => new Set())
  const [toasts, setToasts] = useState([])
  const filtersRef = useRef({ riskFilter, statusFilter })
  const selectedRef = useRef(selectedAlertId)

  filtersRef.current = { riskFilter, statusFilter }
  selectedRef.current = selectedAlertId

  const addToast = useCallback((type, title, description = '') => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
    setToasts((prev) => [...prev.slice(-3), { id, type, title, description }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, 5500)
  }, [])

  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const flashRow = useCallback((id) => {
    setFlashedIds((prev) => {
      const next = new Set(prev)
      next.add(id)
      return next
    })
    setTimeout(() => {
      setFlashedIds((prev) => {
        const next = new Set(prev)
        next.delete(id)
        return next
      })
    }, 2400)
  }, [])

  const loadStats = useCallback(async () => {
    try {
      const data = await fetchStats()
      setStats(data)
    } catch (err) {
      console.error('Failed to fetch stats:', err)
    }
  }, [])

  const loadAlerts = useCallback(
    async (risk = riskFilter, st = statusFilter) => {
      setLoadingFeed(true)
      try {
        const data = await fetchAlerts({ riskLevel: risk, status: st })
        setAlerts(data)
      } catch (err) {
        addToast('error', 'Failed to load alerts', err.message)
      } finally {
        setLoadingFeed(false)
      }
    },
    [riskFilter, statusFilter, addToast],
  )

  const openAlert = useCallback(
    async (alertId) => {
      setSelectedAlertId(alertId)
      setLoadingDetail(true)
      setAlertDetail(null)
      try {
        const detail = await fetchAlertDetail(alertId)
        setAlertDetail(detail)
      } catch (err) {
        addToast('error', `Failed to open Alert #${alertId}`, err.message)
        setSelectedAlertId(null)
      } finally {
        setLoadingDetail(false)
      }
    },
    [addToast],
  )

  const refreshDetailIfOpen = useCallback(async (alertId) => {
    if (selectedRef.current !== alertId) return
    try {
      const detail = await fetchAlertDetail(alertId)
      setAlertDetail(detail)
    } catch {
      // ignore transient background refresh error
    }
  }, [])

  useEffect(() => {
    loadStats()
  }, [loadStats])

  useEffect(() => {
    loadAlerts(riskFilter, statusFilter)
  }, [riskFilter, statusFilter, loadAlerts])

  useEffect(() => {
    const close = createAlertsSocket({
      onStatusChange: setWsStatus,
      getFilters: () => ({
        riskLevel: filtersRef.current.riskFilter,
        status: filtersRef.current.statusFilter,
      }),
      onPollAlerts: (polledAlerts) => {
        setAlerts(polledAlerts)
        loadStats()
        if (selectedRef.current) {
          refreshDetailIfOpen(selectedRef.current)
        }
      },
      onMessage: (msg) => {
        if (msg?.event === 'alert_created' && msg.alert) {
          const incoming = msg.alert
          const { riskFilter: rf, statusFilter: sf } = filtersRef.current
          const matchesRisk = rf === 'ALL' || incoming.risk_level === rf
          const matchesStatus = sf === 'ALL' || incoming.status === sf
          if (matchesRisk && matchesStatus) {
            setAlerts((prev) => {
              if (prev.some((a) => a.id === incoming.id)) return prev
              return [incoming, ...prev]
            })
            flashRow(incoming.id)
          }
          loadStats()
          addToast(
            'info',
            `New ${incoming.risk_level} Alert #${incoming.id}`,
            `${incoming.customer_name} · Score ${Number(incoming.risk_score).toFixed(1)}`,
          )
        } else if (msg?.event === 'alert_updated') {
          setAlerts((prev) =>
            prev.map((a) => (a.id === msg.alert_id ? { ...a, status: msg.alert_status } : a)),
          )
          loadStats()
          refreshDetailIfOpen(msg.alert_id)
        }
      },
    })
    return close
  }, [addToast, flashRow, loadStats, refreshDetailIfOpen])

  const handleTriggerScenario = async (scenarioNumber) => {
    setRunningScenario(scenarioNumber)
    try {
      const res = await triggerDemoScenario(scenarioNumber)
      addToast(
        'success',
        `Scenario ${scenarioNumber} Complete`,
        `Alert #${res.alert_id} · Score ${Number(res.risk_score).toFixed(1)} (${res.risk_level})`,
      )
      await Promise.all([loadStats(), loadAlerts(riskFilter, statusFilter)])
      if (res.alert_id) {
        flashRow(res.alert_id)
        await openAlert(res.alert_id)
      }
    } catch (err) {
      addToast('error', `Scenario ${scenarioNumber} failed`, err.message)
    } finally {
      setRunningScenario(null)
    }
  }

  const handleSubmitAction = async (alertId, decision, notes) => {
    setSubmittingAction(decision)
    try {
      const res = await submitAlertAction(alertId, decision, notes)
      addToast(
        'success',
        `Alert #${alertId} Updated`,
        `${decision.replace(/_/g, ' ')} → ${res.alert_status.replace(/_/g, ' ')}`,
      )
      await Promise.all([loadStats(), loadAlerts(riskFilter, statusFilter), openAlert(alertId)])
      return true
    } catch (err) {
      addToast('error', 'Failed to save analyst decision', err.message)
      return false
    } finally {
      setSubmittingAction(null)
    }
  }

  return (
    <div className="min-h-screen text-slate-100">
      <TopBar
        wsStatus={wsStatus}
        runningScenario={runningScenario}
        onTriggerScenario={handleTriggerScenario}
      />

      <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-5 sm:px-6">
        <KpiBar stats={stats} loading={loadingFeed && stats.total_transactions === 0} />
        <RiskTrendChart alerts={alerts} />
        <AlertFeed
          alerts={alerts}
          loading={loadingFeed}
          riskFilter={riskFilter}
          statusFilter={statusFilter}
          selectedAlertId={selectedAlertId}
          flashedIds={flashedIds}
          onRiskFilterChange={setRiskFilter}
          onStatusFilterChange={setStatusFilter}
          onSelectAlert={openAlert}
          onRefresh={() => {
            loadStats()
            loadAlerts(riskFilter, statusFilter)
          }}
        />
      </main>

      <CaseDrawer
        alertId={selectedAlertId}
        detail={alertDetail}
        loading={loadingDetail}
        submittingAction={submittingAction}
        onClose={() => {
          setSelectedAlertId(null)
          setAlertDetail(null)
        }}
        onSubmitAction={handleSubmitAction}
      />

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </div>
  )
}

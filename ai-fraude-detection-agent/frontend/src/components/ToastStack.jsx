import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'

const TOAST_STYLES = {
  success: {
    border: 'border-emerald-500/40',
    icon: CheckCircle2,
    iconColor: 'text-emerald-400',
  },
  error: {
    border: 'border-rose-500/40',
    icon: AlertCircle,
    iconColor: 'text-rose-400',
  },
  info: {
    border: 'border-cyan-500/40',
    icon: Info,
    iconColor: 'text-cyan-400',
  },
}

export default function ToastStack({ toasts, onDismiss }) {
  if (!toasts.length) return null

  return (
    <div className="fixed right-5 bottom-5 z-50 flex w-full max-w-sm flex-col gap-2.5 pointer-events-none">
      {toasts.map((toast) => {
        const style = TOAST_STYLES[toast.type] || TOAST_STYLES.info
        const Icon = style.icon
        return (
          <div
            key={toast.id}
            className={`pointer-events-auto flex items-start gap-3 rounded-xl border ${style.border} bg-[#0f1729]/95 p-3.5 shadow-2xl shadow-black/50 backdrop-blur-md`}
          >
            <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${style.iconColor}`} />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-slate-100">{toast.title}</p>
              {toast.description && (
                <p className="mt-0.5 text-xs text-slate-400 leading-relaxed">{toast.description}</p>
              )}
            </div>
            <button
              type="button"
              onClick={() => onDismiss(toast.id)}
              className="rounded-md p-0.5 text-slate-500 hover:bg-slate-800 hover:text-slate-200"
              aria-label="Dismiss notification"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )
      })}
    </div>
  )
}

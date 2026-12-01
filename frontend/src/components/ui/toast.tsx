import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from 'react'
import { cn } from '@/lib/cn'

type ToastKind = 'info' | 'success' | 'error'
type ToastItem = { id: number; kind: ToastKind; title: string; description?: string }

type ToastApi = {
  info: (title: string, description?: string) => void
  success: (title: string, description?: string) => void
  error: (title: string, description?: string) => void
}

const ToastContext = createContext<ToastApi | null>(null)

const DURATION_MS: Record<ToastKind, number> = { info: 5000, success: 4000, error: 9000 }
const MAX_VISIBLE = 4

const icons = { info: Info, success: CheckCircle2, error: AlertCircle }
const iconColor: Record<ToastKind, string> = {
  info: 'text-accent',
  success: 'text-success',
  error: 'text-danger',
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])
  const nextId = useRef(1)

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id))
  }, [])

  const show = useCallback(
    (kind: ToastKind, title: string, description?: string) => {
      const id = nextId.current++
      setToasts((current) => {
        // Don't stack the same message twice (for example several failed requests at once).
        const others = current.filter((toast) => toast.title !== title || toast.description !== description)
        return [...others, { id, kind, title, description }].slice(-MAX_VISIBLE)
      })
      window.setTimeout(() => dismiss(id), DURATION_MS[kind])
    },
    [dismiss],
  )

  const api = useMemo<ToastApi>(
    () => ({
      info: (title, description) => show('info', title, description),
      success: (title, description) => show('success', title, description),
      error: (title, description) => show('error', title, description),
    }),
    [show],
  )

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        role="region"
        aria-label="Notifications"
        className="pointer-events-none fixed inset-x-0 bottom-0 z-50 flex flex-col items-center gap-2 p-4 sm:items-end"
      >
        {toasts.map((toast) => {
          const Icon = icons[toast.kind]
          return (
            <div
              key={toast.id}
              role={toast.kind === 'error' ? 'alert' : 'status'}
              className={cn(
                'pointer-events-auto flex w-full max-w-sm animate-pop-in items-start gap-3 rounded-lg border',
                'border-border bg-surface p-3.5 shadow-pop',
              )}
            >
              <Icon className={cn('mt-0.5 h-[18px] w-[18px] shrink-0', iconColor[toast.kind])} aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-foreground">{toast.title}</p>
                {toast.description && (
                  <p className="mt-0.5 break-words text-[13px] text-muted-foreground">{toast.description}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => dismiss(toast.id)}
                aria-label="Dismiss notification"
                className="-m-1 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useToast(): ToastApi {
  const value = useContext(ToastContext)
  if (!value) throw new Error('useToast must be used inside <ToastProvider>')
  return value
}

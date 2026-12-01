import { AlertTriangle, Info, Loader2, type LucideIcon } from 'lucide-react'
import type { HTMLAttributes, ReactNode } from 'react'
import { cn } from '@/lib/cn'

/* ---------- Skeleton ---------- */

/** A grey placeholder block shown while content is loading. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn('animate-pulse rounded-md bg-muted', className)} />
}

/** A few skeleton lines that look like a paragraph. */
export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn('space-y-2.5', className)} aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cn('h-3.5', i === lines - 1 ? 'w-2/3' : 'w-full')} />
      ))}
    </div>
  )
}

/* ---------- Spinner ---------- */

export function Spinner({ className, label }: { className?: string; label?: string }) {
  return (
    <span role="status" className="inline-flex items-center gap-2 text-sm text-muted-foreground">
      <Loader2 className={cn('h-4 w-4 animate-spin', className)} aria-hidden="true" />
      {label ? <span>{label}</span> : <span className="sr-only">Loading</span>}
    </span>
  )
}

/* ---------- Badge ---------- */

type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger'

const badgeTones: Record<BadgeTone, string> = {
  neutral: 'bg-muted text-muted-foreground',
  accent: 'bg-accent-soft text-accent',
  success: 'bg-success-soft text-success',
  warning: 'bg-warning-soft text-warning',
  danger: 'bg-danger-soft text-danger',
}

export function Badge({
  tone = 'neutral',
  className,
  children,
  ...props
}: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium',
        badgeTones[tone],
        className,
      )}
      {...props}
    >
      {children}
    </span>
  )
}

/* ---------- Progress bar ---------- */

type ProgressProps = {
  /** 0 to 100. Leave out for "working, but we can't say how far along". */
  value?: number | null
  label: string
  className?: string
}

export function Progress({ value, label, className }: ProgressProps) {
  const determinate = typeof value === 'number' && Number.isFinite(value)
  const clamped = determinate ? Math.min(100, Math.max(0, value)) : 0
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={determinate ? Math.round(clamped) : undefined}
      className={cn('h-1.5 w-full overflow-hidden rounded-full bg-muted', className)}
    >
      {determinate ? (
        <div
          className="h-full rounded-full bg-primary transition-[width] duration-500 ease-out"
          style={{ width: `${clamped}%` }}
        />
      ) : (
        <div className="h-full w-2/5 animate-indeterminate rounded-full bg-primary" />
      )}
    </div>
  )
}

/* ---------- Card ---------- */

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('rounded-xl border border-border bg-surface', className)} {...props} />
}

/* ---------- Empty state ---------- */

type EmptyStateProps = {
  icon: LucideIcon
  title: string
  description?: ReactNode
  /** Usually one button. */
  action?: ReactNode
  className?: string
}

export function EmptyState({ icon: Icon, title, description, action, className }: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center rounded-xl border border-dashed border-border-strong/60 px-6 py-12 text-center',
        className,
      )}
    >
      <div className="flex h-11 w-11 items-center justify-center rounded-full bg-muted text-muted-foreground">
        <Icon className="h-5 w-5" aria-hidden="true" />
      </div>
      <h3 className="mt-4 text-[15px] font-semibold text-foreground">{title}</h3>
      {description && <p className="mt-1.5 max-w-md text-sm text-muted-foreground">{description}</p>}
      {action && <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  )
}

/* ---------- Callout ---------- */

type CalloutTone = 'info' | 'warning' | 'danger'

const calloutTones: Record<CalloutTone, string> = {
  info: 'border-accent/20 bg-accent-soft/60 text-foreground',
  warning: 'border-warning/25 bg-warning-soft text-foreground',
  danger: 'border-danger/25 bg-danger-soft text-foreground',
}
const calloutIconColor: Record<CalloutTone, string> = {
  info: 'text-accent',
  warning: 'text-warning',
  danger: 'text-danger',
}

type CalloutProps = {
  tone?: CalloutTone
  title?: string
  children?: ReactNode
  action?: ReactNode
  className?: string
}

/** A highlighted note: information, a warning, or an error with a retry button. */
export function Callout({ tone = 'info', title, children, action, className }: CalloutProps) {
  const Icon = tone === 'info' ? Info : AlertTriangle
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'note'}
      className={cn('flex gap-3 rounded-lg border p-3.5 text-sm', calloutTones[tone], className)}
    >
      <Icon className={cn('mt-0.5 h-[18px] w-[18px] shrink-0', calloutIconColor[tone])} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        {title && <p className="font-medium">{title}</p>}
        {children && <div className={cn('text-muted-foreground', title && 'mt-0.5')}>{children}</div>}
        {action && <div className="mt-3">{action}</div>}
      </div>
    </div>
  )
}

/* ---------- Page scaffolding ---------- */

/** The standard centred column that normal pages sit in. */
export function PageContainer({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn('mx-auto w-full max-w-5xl px-4 py-6 sm:px-8 sm:py-10', className)}>{children}</div>
}

type PageHeaderProps = {
  title: string
  description?: ReactNode
  /** Buttons shown on the right. */
  actions?: ReactNode
}

export function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-x-6 gap-y-3 sm:mb-8">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function SectionTitle({ children, className }: { children: ReactNode; className?: string }) {
  return <h2 className={cn('text-[15px] font-semibold text-foreground', className)}>{children}</h2>
}

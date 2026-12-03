import { cn } from '@/lib/cn'

/**
 * The Notebook XL logo: the Notre Dame monogram (public/nd-logo.svg, in
 * its own gold, which reads on both the light and the dark sidebar) plus the name.
 */
export function Wordmark({ compact = false, className }: { compact?: boolean; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-2.5', className)}>
      {/* Decorative: the name next to it (kept for screen readers when hidden) says what this is. */}
      <img src="/nd-logo.svg" alt="" width={24} height={24} className="h-6 w-6 shrink-0" draggable={false} />
      <span className={cn('text-[15px] font-medium tracking-tight text-foreground', compact && 'sr-only')}>
        Notebook <span className="font-extrabold">XL</span>
      </span>
    </span>
  )
}

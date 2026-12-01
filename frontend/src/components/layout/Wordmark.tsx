import { BookOpen } from 'lucide-react'
import { cn } from '@/lib/cn'

/** The StudyPartner AI logo: a small mark plus the name. */
export function Wordmark({ compact = false, className }: { compact?: boolean; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-2.5', className)}>
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
        <BookOpen className="h-4 w-4" aria-hidden="true" />
      </span>
      <span className={cn('text-[15px] font-semibold tracking-tight text-foreground', compact && 'sr-only')}>
        StudyPartner <span className="text-muted-foreground">AI</span>
      </span>
    </span>
  )
}

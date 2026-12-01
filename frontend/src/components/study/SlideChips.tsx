import { Presentation } from 'lucide-react'
import { Link } from 'react-router-dom'
import { cn } from '@/lib/cn'
import { lecturePath } from '@/lib/routes'

type SlideChipsProps = {
  lectureId: string
  slideNumbers: readonly number[]
  /** Text in front of the chips, for example "From". */
  label?: string
  className?: string
}

/** Small links back to the slides a flashcard or quiz question is based on. */
export function SlideChips({ lectureId, slideNumbers, label = 'From', className }: SlideChipsProps) {
  if (slideNumbers.length === 0) return null
  return (
    <div className={cn('flex flex-wrap items-center gap-1.5 text-[13px] text-muted-foreground', className)}>
      <span>{label}</span>
      <ul className="flex flex-wrap gap-1.5" aria-label="Slide references">
        {slideNumbers.map((number) => (
          <li key={number}>
            <Link
              to={lecturePath(lectureId, 'slides', { slide: number })}
              // The card behind a chip may be clickable too: only follow the link.
              onClick={(event) => event.stopPropagation()}
              className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-2 py-0.5 text-xs font-medium text-foreground transition-colors hover:border-border-strong hover:bg-muted"
            >
              <Presentation className="h-3 w-3 text-muted-foreground" aria-hidden="true" />
              Slide {number}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

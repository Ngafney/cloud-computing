import { CheckCircle2, RotateCcw } from 'lucide-react'
import { forwardRef } from 'react'
import type { CardState, Flashcard } from '@/api/studyTypes'
import { Markdown } from '@/components/Markdown'
import { Badge } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { CARD_TYPE_LABELS } from '@/lib/flashcards'

type FlipCardProps = {
  card: Flashcard
  flipped: boolean
  onFlip: () => void
  /** The student's mark for this card, if any. */
  state: CardState | undefined
  /** 1-based position in the deck, for screen readers. */
  position: number
  total: number
}

const face =
  'col-start-1 row-start-1 flex min-h-[17rem] flex-col rounded-2xl border border-border bg-surface p-5 shadow-sm ' +
  'transition-colors [-webkit-backface-visibility:hidden] [backface-visibility:hidden] sm:min-h-[20rem] sm:p-8'

/**
 * One flashcard that turns over. Both sides sit in the same grid cell, so the
 * card is always as tall as its longer side and nothing jumps when it flips.
 *
 * Click or tap flips it. With the keyboard: Enter while the card has focus,
 * or Space anywhere on the page (handled by the deck).
 */
export const FlipCard = forwardRef<HTMLDivElement, FlipCardProps>(function FlipCard(
  { card, flipped, onFlip, state, position, total },
  ref,
) {
  return (
    <div
      ref={ref}
      role="group"
      aria-roledescription="flashcard"
      aria-label={`Card ${position} of ${total}, ${flipped ? 'answer' : 'question'} side`}
      tabIndex={0}
      onClick={onFlip}
      onKeyDown={(event) => {
        if (event.key === 'Enter' && event.target === event.currentTarget) {
          event.preventDefault()
          onFlip()
        }
      }}
      className="cursor-pointer rounded-2xl [perspective:1600px] focus-visible:outline-offset-4"
    >
      <div
        className={cn(
          'grid transition-transform duration-500 ease-out [transform-style:preserve-3d]',
          flipped && '[transform:rotateY(180deg)]',
        )}
      >
        <div aria-hidden={flipped} className={cn(face, flipped && 'pointer-events-none')}>
          <CardHeader side="Question" card={card} state={state} />
          <div className="flex flex-1 items-center justify-center py-6">
            <Markdown className="w-full text-center text-lg leading-relaxed sm:text-xl">{card.front}</Markdown>
          </div>
          <FlipHint />
        </div>

        <div
          aria-hidden={!flipped}
          className={cn(face, 'bg-subtle [transform:rotateY(180deg)]', !flipped && 'pointer-events-none')}
        >
          <CardHeader side="Answer" card={card} state={state} />
          <div className="flex flex-1 items-center justify-center py-6">
            <Markdown className="w-full max-w-2xl text-base">{card.back}</Markdown>
          </div>
          <FlipHint />
        </div>
      </div>
      <span className="sr-only" aria-live="polite">
        {flipped ? 'Showing the answer.' : 'Showing the question.'}
      </span>
    </div>
  )
})

function CardHeader({ side, card, state }: { side: string; card: Flashcard; state: CardState | undefined }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{side}</span>
      <span className="flex flex-wrap justify-end gap-1.5">
        {state === 'known' && (
          <Badge tone="success">
            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
            Known
          </Badge>
        )}
        {state === 'review' && (
          <Badge tone="warning">
            <RotateCcw className="h-3 w-3" aria-hidden="true" />
            Needs review
          </Badge>
        )}
        <Badge>{CARD_TYPE_LABELS[card.type] ?? 'Concept'}</Badge>
      </span>
    </div>
  )
}

function FlipHint() {
  return (
    <p className="text-center text-xs text-subtle-foreground">
      <span className="sm:hidden">Tap to flip</span>
      <span className="hidden sm:inline">Click or press Space to flip</span>
    </p>
  )
}

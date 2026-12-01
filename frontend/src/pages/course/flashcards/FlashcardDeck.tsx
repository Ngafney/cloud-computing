import { CheckCircle2, ChevronLeft, ChevronRight, RefreshCw, RotateCcw, Shuffle } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { errorMessage } from '@/api/errors'
import { useSetCardState } from '@/api/studyQueries'
import type { CardState, FlashcardsResponse } from '@/api/studyTypes'
import type { Lecture } from '@/api/types'
import { SlideChips } from '@/components/study/SlideChips'
import { Button, buttonClasses } from '@/components/ui/button'
import { EmptyState, Progress } from '@/components/ui/primitives'
import { useToast } from '@/components/ui/toast'
import { cn } from '@/lib/cn'
import { buildDeck, clampIndex, deckLabel, nextCardState, shuffled, summarizeProgress } from '@/lib/flashcards'
import { formatDateTime } from '@/lib/format'
import { FlipCard } from './FlipCard'

type FlashcardDeckProps = {
  lecture: Lecture
  /** A "ready" flashcards response with at least one card. */
  data: FlashcardsResponse
}

/** The study view: one large card, navigation, shuffle, and "Know it" / "Needs review" marks. */
export function FlashcardDeck({ lecture, data }: FlashcardDeckProps) {
  const { cards, progress } = data
  const lectureId = lecture.lecture_id
  const setCardState = useSetCardState(lectureId)
  const toast = useToast()
  const cardRef = useRef<HTMLDivElement>(null)

  /** Card ids in shuffled order, or null for the order they were written in. */
  const [order, setOrder] = useState<string[] | null>(null)
  const [onlyReview, setOnlyReview] = useState(false)
  const [index, setIndex] = useState(0)
  /** The card that is turned over. Moving to another card shows its question side again. */
  const [flippedId, setFlippedId] = useState<string | null>(null)

  const deck = useMemo(() => buildDeck(cards, { order, onlyReview, progress }), [cards, order, onlyReview, progress])
  const summary = useMemo(() => summarizeProgress(cards, progress), [cards, progress])
  const position = clampIndex(index, deck.length)
  const card = deck[position]
  const state = card ? progress[card.card_id] : undefined
  const flipped = !!card && flippedId === card.card_id

  const show = (nextIndex: number) => {
    setIndex(clampIndex(nextIndex, deck.length))
    setFlippedId(null)
  }
  const go = (delta: number) => show(position + delta)
  const flip = () => {
    if (card) setFlippedId(flipped ? null : card.card_id)
  }
  const restart = (change: () => void) => {
    change()
    setIndex(0)
    setFlippedId(null)
  }

  const mark = (pressed: CardState) => {
    if (!card) return
    const next = nextCardState(state, pressed)
    setCardState.mutate(
      { cardId: card.card_id, state: next },
      { onError: (error) => toast.error('Your progress couldn’t be saved', errorMessage(error)) },
    )
    // Keep Space meaning "flip" (not "press this button again") for the next card.
    focusCard.current = true
    if (next === null) return
    // With the filter on, a card that is no longer "needs review" leaves the deck
    // and the next one takes its place. Otherwise step forward.
    if (onlyReview && next !== 'review') setFlippedId(null)
    else if (position < deck.length - 1) go(1)
  }

  // After a mark, move the keyboard focus to the card that is now showing (it may be a new element).
  const focusCard = useRef(false)
  useEffect(() => {
    if (!focusCard.current) return
    focusCard.current = false
    cardRef.current?.focus({ preventScroll: true })
  })

  // Keyboard: arrows move between cards, Space flips.
  const keys = useRef({ go, flip })
  useEffect(() => {
    keys.current = { go, flip }
  })
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return
      const target = event.target instanceof HTMLElement ? event.target : null
      const tag = target?.tagName ?? ''
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target?.isContentEditable) return
      if (event.key === 'ArrowRight') {
        event.preventDefault()
        keys.current.go(1)
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault()
        keys.current.go(-1)
      } else if (event.key === ' ' && tag !== 'BUTTON' && tag !== 'A') {
        // On a button or link, Space already means "press this".
        event.preventDefault()
        keys.current.flip()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  return (
    <section aria-label={`Flashcards for ${lecture.title}`}>
      <p className="mb-5 border-b border-border pb-3 text-[13px] text-muted-foreground">
        {cards.length} flashcards for <span className="font-medium text-foreground">{lecture.title}</span>
        {data.generated_at ? ` · Generated ${formatDateTime(data.generated_at)}` : ''}
        {data.model_id ? ` · ${data.model_id}` : ''}. AI-written: check anything important against your slides.
      </p>

      <div className="mx-auto max-w-3xl">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <p className="text-sm font-semibold tabular-nums text-foreground">
            <span className="sr-only">Card </span>
            {deckLabel(position, deck.length, summary.known)}
            {summary.review > 0 && (
              <span className="font-normal text-muted-foreground"> · {summary.review} to review</span>
            )}
          </p>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <label className="inline-flex cursor-pointer select-none items-center gap-2 text-[13px] text-foreground">
              <input
                type="checkbox"
                className="h-4 w-4 cursor-pointer rounded border-border-strong accent-[hsl(var(--primary))]"
                checked={onlyReview}
                onChange={(event) => restart(() => setOnlyReview(event.target.checked))}
              />
              Only needs review
            </label>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => restart(() => setOrder(shuffled(cards.map((c) => c.card_id))))}
            >
              <Shuffle className="h-3.5 w-3.5" aria-hidden="true" />
              Shuffle
            </Button>
            {order && (
              <Button variant="ghost" size="sm" onClick={() => restart(() => setOrder(null))}>
                Original order
              </Button>
            )}
          </div>
        </div>

        <Progress
          value={summary.total ? (summary.known / summary.total) * 100 : 0}
          label={`${summary.known} of ${summary.total} cards known`}
          className="mt-3"
        />

        {!card ? (
          <EmptyState
            className="mt-5"
            icon={CheckCircle2}
            title="No cards need review"
            description="Cards you mark “Needs review” are collected here, so you can go over just those."
            action={
              <Button variant="secondary" onClick={() => restart(() => setOnlyReview(false))}>
                Show all cards
              </Button>
            }
          />
        ) : (
          <>
            <div className="mt-5">
              {/* A fresh element per card: the next card never turns over on screen, which
                  would show its answer for a moment. */}
              <FlipCard
                key={card.card_id}
                ref={cardRef}
                card={card}
                flipped={flipped}
                onFlip={flip}
                state={state}
                position={position + 1}
                total={deck.length}
              />
            </div>

            <SlideChips
              lectureId={lectureId}
              slideNumbers={card.slide_numbers}
              className="mt-3 min-h-[1.625rem] justify-center"
            />

            <div className="mt-4 flex items-center justify-center gap-2">
              <Button
                variant="secondary"
                onClick={() => go(-1)}
                disabled={position === 0}
                aria-label="Previous card"
                className="px-3 sm:px-4"
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                <span className="hidden sm:inline">Previous</span>
              </Button>
              <Button variant="secondary" onClick={flip} className="min-w-[9.5rem]">
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                {flipped ? 'Show question' : 'Show answer'}
              </Button>
              <Button
                variant="secondary"
                onClick={() => go(1)}
                disabled={position >= deck.length - 1}
                aria-label="Next card"
                className="px-3 sm:px-4"
              >
                <span className="hidden sm:inline">Next</span>
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>

            <div className="mx-auto mt-3 grid max-w-md grid-cols-2 gap-2">
              <button
                type="button"
                aria-pressed={state === 'review'}
                onClick={() => mark('review')}
                className={cn(
                  buttonClasses('secondary', 'md', 'h-10'),
                  state === 'review' && 'border-warning/50 bg-warning-soft text-warning hover:bg-warning-soft',
                )}
              >
                <RotateCcw className="h-4 w-4" aria-hidden="true" />
                Needs review
              </button>
              <button
                type="button"
                aria-pressed={state === 'known'}
                onClick={() => mark('known')}
                className={cn(
                  buttonClasses('secondary', 'md', 'h-10'),
                  state === 'known' && 'border-success/50 bg-success-soft text-success hover:bg-success-soft',
                )}
              >
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                Know it
              </button>
            </div>

            {summary.total > 0 && summary.known === summary.total && (
              <p role="status" className="mt-4 text-center text-sm font-medium text-success">
                You’ve marked every card as known. Shuffle and go again to make it stick.
              </p>
            )}
            <p className="mt-4 hidden text-center text-xs text-subtle-foreground sm:block">
              Keyboard: Space flips the card, ← and → move between cards.
            </p>
          </>
        )}
      </div>
    </section>
  )
}

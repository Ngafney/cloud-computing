import type { CardState, Flashcard, FlashcardProgress, FlashcardType } from '@/api/studyTypes'

/** Pure helpers for the flashcard deck. Covered by study.test.ts. */

export const CARD_TYPE_LABELS: Record<FlashcardType, string> = {
  concept: 'Concept',
  definition: 'Definition',
  formula: 'Formula',
  application: 'Application',
  comparison: 'Comparison',
}

/** A shuffled copy (Fisher–Yates). `random` can be replaced in tests. */
export function shuffled<T>(items: readonly T[], random: () => number = Math.random): T[] {
  const result = [...items]
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1))
    ;[result[i], result[j]] = [result[j]!, result[i]!]
  }
  return result
}

type DeckOptions = {
  /** Card ids in the order to show them (from Shuffle), or null for the original order. */
  order: readonly string[] | null
  /** Show only the cards marked "needs review". */
  onlyReview: boolean
  progress: FlashcardProgress
}

/**
 * The cards to step through. Cards that are missing from `order` (for example
 * after the deck was regenerated) keep their original place at the end.
 */
export function buildDeck(cards: readonly Flashcard[], { order, onlyReview, progress }: DeckOptions): Flashcard[] {
  let deck = [...cards]
  if (order) {
    const position = new Map(order.map((cardId, index) => [cardId, index]))
    deck = deck
      .map((card, index) => ({ card, rank: position.get(card.card_id) ?? order.length + index }))
      .sort((a, b) => a.rank - b.rank)
      .map((entry) => entry.card)
  }
  return onlyReview ? deck.filter((card) => progress[card.card_id] === 'review') : deck
}

export type ProgressSummary = { total: number; known: number; review: number; unmarked: number }

/** Counts over ALL cards of the lecture, whatever filter is on. Marks for cards that no longer exist are ignored. */
export function summarizeProgress(cards: readonly Flashcard[], progress: FlashcardProgress): ProgressSummary {
  let known = 0
  let review = 0
  for (const card of cards) {
    if (progress[card.card_id] === 'known') known++
    else if (progress[card.card_id] === 'review') review++
  }
  return { total: cards.length, known, review, unmarked: cards.length - known - review }
}

/** "12 / 24 · 8 known": where you are in the deck, and how many cards you know overall. */
export function deckLabel(index: number, deckSize: number, known: number): string {
  const position = deckSize === 0 ? 0 : Math.min(Math.max(index, 0), deckSize - 1) + 1
  return `${position} / ${deckSize} · ${known} known`
}

/** Keeps an index inside the deck (a card can leave the deck when the filter is on). */
export function clampIndex(index: number, deckSize: number): number {
  if (deckSize <= 0) return 0
  return Math.min(Math.max(index, 0), deckSize - 1)
}

/** Pressing the button for the state a card already has clears the mark. */
export function nextCardState(current: CardState | undefined, pressed: CardState): CardState | null {
  return current === pressed ? null : pressed
}

/** A copy of the progress map with one card changed (`null` removes the mark). */
export function applyCardState(
  progress: FlashcardProgress,
  cardId: string,
  state: CardState | null,
): FlashcardProgress {
  const next = { ...progress }
  if (state === null) delete next[cardId]
  else next[cardId] = state
  return next
}

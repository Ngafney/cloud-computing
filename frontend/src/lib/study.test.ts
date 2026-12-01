import { describe, expect, it } from 'vitest'
import type { Flashcard, FlashcardProgress, QuizQuestion, QuizScore } from '@/api/studyTypes'
import {
  applyCardState,
  buildDeck,
  clampIndex,
  deckLabel,
  nextCardState,
  shuffled,
  summarizeProgress,
} from './flashcards'
import {
  answeredCount,
  answerText,
  buildSubmission,
  formatNumber,
  formatPercent,
  isAnswered,
  isSelfGraded,
  parseNumericAnswer,
  QUESTION_TYPES,
  quizTitle,
  resultTone,
  summarizeScore,
  toggleType,
  toleranceLabel,
  typesLabel,
} from './quiz'

const card = (id: string): Flashcard => ({
  card_id: id,
  front: `Front ${id}`,
  back: `Back ${id}`,
  type: 'concept',
  slide_numbers: [1],
})
const cards = ['c01', 'c02', 'c03', 'c04', 'c05'].map(card)
const ids = (deck: Flashcard[]) => deck.map((c) => c.card_id)

/** A repeatable stand-in for Math.random (the "mulberry32" generator). */
function seededRandom(seed: number): () => number {
  let state = seed >>> 0
  return () => {
    state = (state + 0x6d2b79f5) >>> 0
    let t = state
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

describe('flashcards: shuffle', () => {
  it('keeps every card exactly once and leaves the original list alone', () => {
    const original = ids(cards)
    for (let seed = 1; seed <= 25; seed++) {
      const result = shuffled(original, seededRandom(seed))
      expect([...result].sort()).toEqual(original)
    }
    expect(original).toEqual(['c01', 'c02', 'c03', 'c04', 'c05'])
  })

  it('actually changes the order, and can produce every position', () => {
    const original = ids(cards)
    const firsts = new Set<string>()
    let changed = 0
    for (let seed = 1; seed <= 60; seed++) {
      const result = shuffled(original, seededRandom(seed))
      firsts.add(result[0]!)
      if (result.join() !== original.join()) changed++
    }
    expect(firsts.size).toBe(5)
    expect(changed).toBeGreaterThan(50)
  })

  it('is the plain Fisher–Yates walk for a known random sequence', () => {
    // random() = 0 always swaps with the first element.
    expect(shuffled([1, 2, 3, 4], () => 0)).toEqual([2, 3, 4, 1])
    // random() just under 1 swaps each element with itself.
    expect(shuffled([1, 2, 3, 4], () => 0.999999)).toEqual([1, 2, 3, 4])
    expect(shuffled([], () => 0.5)).toEqual([])
    expect(shuffled(['only'], () => 0.5)).toEqual(['only'])
  })
})

describe('flashcards: deck and progress', () => {
  const progress: FlashcardProgress = { c01: 'known', c02: 'review', c04: 'review', gone: 'known' }

  it('shows cards in their original order by default', () => {
    expect(ids(buildDeck(cards, { order: null, onlyReview: false, progress }))).toEqual(ids(cards))
  })

  it('follows the shuffled order, with unknown cards at the end', () => {
    const order = ['c04', 'c02', 'c05']
    expect(ids(buildDeck(cards, { order, onlyReview: false, progress }))).toEqual(['c04', 'c02', 'c05', 'c01', 'c03'])
    // An id that no longer exists is simply skipped.
    expect(ids(buildDeck(cards, { order: ['zzz', 'c03'], onlyReview: false, progress: {} }))[0]).toBe('c03')
  })

  it('filters to the cards marked "needs review", keeping the order', () => {
    expect(ids(buildDeck(cards, { order: null, onlyReview: true, progress }))).toEqual(['c02', 'c04'])
    expect(ids(buildDeck(cards, { order: ['c04', 'c02'], onlyReview: true, progress }))).toEqual(['c04', 'c02'])
    expect(buildDeck(cards, { order: null, onlyReview: true, progress: { c01: 'known' } })).toEqual([])
  })

  it('counts known, review and unmarked cards, ignoring marks for cards that no longer exist', () => {
    expect(summarizeProgress(cards, progress)).toEqual({ total: 5, known: 1, review: 2, unmarked: 2 })
    expect(summarizeProgress(cards, {})).toEqual({ total: 5, known: 0, review: 0, unmarked: 5 })
    expect(summarizeProgress([], progress)).toEqual({ total: 0, known: 0, review: 0, unmarked: 0 })
  })

  it('writes the progress line', () => {
    expect(deckLabel(11, 24, 8)).toBe('12 / 24 · 8 known')
    expect(deckLabel(0, 1, 0)).toBe('1 / 1 · 0 known')
    expect(deckLabel(99, 24, 24)).toBe('24 / 24 · 24 known')
    expect(deckLabel(0, 0, 3)).toBe('0 / 0 · 3 known')
  })

  it('keeps the position inside the deck', () => {
    expect(clampIndex(3, 10)).toBe(3)
    expect(clampIndex(-1, 10)).toBe(0)
    expect(clampIndex(10, 10)).toBe(9)
    expect(clampIndex(4, 0)).toBe(0)
  })

  it('toggles a mark when the same button is pressed twice', () => {
    expect(nextCardState(undefined, 'known')).toBe('known')
    expect(nextCardState('known', 'known')).toBeNull()
    expect(nextCardState('known', 'review')).toBe('review')
    expect(nextCardState('review', 'review')).toBeNull()
  })

  it('updates the progress map without changing the old one', () => {
    const before: FlashcardProgress = { c01: 'known' }
    expect(applyCardState(before, 'c02', 'review')).toEqual({ c01: 'known', c02: 'review' })
    expect(applyCardState(before, 'c01', 'review')).toEqual({ c01: 'review' })
    expect(applyCardState(before, 'c01', null)).toEqual({})
    expect(applyCardState(before, 'c09', null)).toEqual({ c01: 'known' })
    expect(before).toEqual({ c01: 'known' })
  })
})

const question = (id: string, type: QuizQuestion['type'], extra: Partial<QuizQuestion> = {}): QuizQuestion => ({
  question_id: id,
  type,
  prompt: `Prompt ${id}`,
  slide_numbers: [1],
  difficulty: 'medium',
  ...extra,
})
const quiz: QuizQuestion[] = [
  question('q01', 'multiple_choice', { choices: ['$x > 0$', '$x < 0$', 'zero', 'none'] }),
  question('q02', 'true_false'),
  question('q03', 'computational'),
  question('q04', 'short_answer'),
  question('q05', 'conceptual'),
]

describe('quiz: typed numbers', () => {
  it.each([
    ['0.161', 0.161],
    [' 0.161 ', 0.161],
    ['.5', 0.5],
    ['12', 12],
    ['-3.5', -3.5],
    ['+4', 4],
    ['1.61e-1', 0.161],
    ['2E3', 2000],
    ['0,161', 0.161],
    ['12,5', 12.5],
    ['1,234', 1234],
    ['1,234,567.5', 1234567.5],
    ['1 234.5', 1234.5],
    ['−0.5', -0.5],
  ])('reads %j as %d', (text, expected) => {
    expect(parseNumericAnswer(text)).toBeCloseTo(expected, 10)
  })

  it.each(['', '   ', 'abc', '16.1%', '1/3', 'about 0.2', '0.1.2', '1,23,4', '--1', 'NaN', 'Infinity', '1e999', '0x10'])(
    'rejects %j',
    (text) => {
      expect(parseNumericAnswer(text)).toBeNull()
    },
  )
})

describe('quiz: answers', () => {
  it('knows when a question has been answered', () => {
    expect(isAnswered(quiz[0]!, 0)).toBe(true)
    expect(isAnswered(quiz[0]!, undefined)).toBe(false)
    expect(isAnswered(quiz[1]!, false)).toBe(true) // "False" is an answer
    expect(isAnswered(quiz[1]!, 'false')).toBe(false)
    expect(isAnswered(quiz[2]!, '0.5')).toBe(true)
    expect(isAnswered(quiz[2]!, '   ')).toBe(false)
    expect(isAnswered(quiz[3]!, 'because')).toBe(true)
    expect(isAnswered(quiz[3]!, '')).toBe(false)
  })

  it('counts answered questions', () => {
    expect(answeredCount(quiz, {})).toBe(0)
    expect(answeredCount(quiz, { q01: 0, q02: false, q03: ' ', q04: 'text', q99: 'ignored' })).toBe(3)
  })

  it('builds the submission: numbers parsed, text trimmed, blanks as null', () => {
    const { answers, invalid } = buildSubmission(quiz, {
      q01: 2,
      q02: false,
      q03: ' 0,161 ',
      q04: '  Because of the base rate.  ',
    })
    expect(answers).toEqual({ q01: 2, q02: false, q03: 0.161, q04: 'Because of the base rate.', q05: null })
    expect(invalid).toEqual([])
  })

  it('reports calculation answers that are not numbers instead of sending them', () => {
    const { answers, invalid } = buildSubmission(quiz, { q03: '16%', q05: '   ' })
    expect(invalid).toEqual(['q03'])
    expect(answers.q03).toBeNull()
    expect(answers.q05).toBeNull()
    expect(Object.keys(answers)).toEqual(['q01', 'q02', 'q03', 'q04', 'q05'])
  })
})

describe('quiz: showing results', () => {
  it('turns answers into readable text', () => {
    const choices = quiz[0]!.choices
    expect(answerText('multiple_choice', 1, choices)).toBe('$x < 0$')
    expect(answerText('multiple_choice', 9, choices)).toBeNull()
    expect(answerText('multiple_choice', null, choices)).toBeNull()
    expect(answerText('true_false', true, undefined)).toBe('True')
    expect(answerText('true_false', false, undefined)).toBe('False')
    expect(answerText('computational', 0.1610169492, undefined)).toBe('0.161017')
    expect(answerText('computational', 10, undefined)).toBe('10')
    expect(answerText('short_answer', 'my words', undefined)).toBe('my words')
    expect(answerText('conceptual', '', undefined)).toBeNull()
  })

  it('formats numbers, percentages and tolerances', () => {
    expect(formatNumber(0.1610169492)).toBe('0.161017')
    expect(formatNumber(0.625)).toBe('0.625')
    expect(formatNumber(2598960)).toBe('2598960')
    expect(formatNumber(1 / 3)).toBe('0.333333')
    expect(formatPercent(70)).toBe('70%')
    expect(formatPercent(66.7)).toBe('66.7%')
    expect(formatPercent(0)).toBe('0%')
    expect(toleranceLabel(0.01)).toBe('±1%')
    expect(toleranceLabel(0.002)).toBe('±0.2%')
    expect(toleranceLabel(undefined)).toBe('±1%')
  })

  it('classifies each result', () => {
    expect(resultTone({ correct: true })).toBe('correct')
    expect(resultTone({ correct: false })).toBe('incorrect')
    expect(resultTone({ correct: null })).toBe('pending')
    expect(isSelfGraded('short_answer')).toBe(true)
    expect(isSelfGraded('conceptual')).toBe(true)
    expect(isSelfGraded('computational')).toBe(false)
    expect(isSelfGraded('multiple_choice')).toBe(false)
  })

  it('summarises a score, mentioning answers that still need a mark', () => {
    const graded: QuizScore = { correct: 7, incorrect: 3, pending: 0, total: 10, percent: 70 }
    expect(summarizeScore(graded)).toEqual({ headline: '7 / 10', percent: '70%', note: null })
    const one = summarizeScore({ correct: 2, incorrect: 2, pending: 1, total: 5, percent: 40 })
    expect(one.headline).toBe('2 / 5')
    expect(one.note).toMatch(/^1 answer is waiting for your own mark/)
    const two = summarizeScore({ correct: 0, incorrect: 1, pending: 2, total: 3, percent: 0 })
    expect(two.note).toMatch(/^2 answers are waiting/)
    expect(two.percent).toBe('0%')
  })

  it('describes a quiz and its question types', () => {
    expect(quizTitle({ difficulty: 'medium', count: 10 })).toBe('Medium · 10 questions')
    expect(quizTitle({ difficulty: 'hard', count: 1 })).toBe('Hard · 1 question')
    expect(typesLabel(QUESTION_TYPES)).toBe('All question types')
    expect(typesLabel(['computational', 'multiple_choice'])).toBe('Multiple choice, Calculation')
    expect(typesLabel(['true_false'])).toBe('True / false')
  })

  it('toggles question types but never removes the last one', () => {
    expect(toggleType(QUESTION_TYPES, 'true_false')).toEqual([
      'multiple_choice',
      'short_answer',
      'computational',
      'conceptual',
    ])
    expect(toggleType(['conceptual'], 'multiple_choice')).toEqual(['multiple_choice', 'conceptual'])
    expect(toggleType(['conceptual'], 'conceptual')).toEqual(['conceptual'])
  })
})

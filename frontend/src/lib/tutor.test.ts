import { describe, expect, it } from 'vitest'
import { ApiError } from '@/api/errors'
import type { TutorCitation } from '@/api/types'
import {
  citationLabel,
  conversationKey,
  EMPTY_CONVERSATION,
  HISTORY_TURN_CHARS,
  historyForRequest,
  loadConversation,
  MAX_QUESTION_CHARS,
  needsLectureNames,
  readAsk,
  remainingLabel,
  remainingToday,
  saveConversation,
  scopeFor,
  slideLink,
  slideQuestion,
  starterPrompts,
  tutorErrorKind,
  tutorPath,
  uniqueCitations,
  utcDay,
  type Conversation,
  type TutorMessage,
} from './tutor'

const LECTURE = '00000000-0000-4000-8000-0000000000a1'
const OTHER = '00000000-0000-4000-8000-0000000000b2'

const cite = (slide_number: number, lecture_id = LECTURE, lecture_title = 'Markov Chains'): TutorCitation => ({
  lecture_id,
  lecture_title,
  slide_number,
})

function fakeStore(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial))
  return {
    data,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
  }
}

describe('slide links', () => {
  it('links a citation to the lecture viewer at that slide', () => {
    expect(slideLink(LECTURE, 14)).toBe(`/lectures/${LECTURE}?slide=14`)
    expect(slideLink('odd id/with?chars', 2)).toBe('/lectures/odd%20id%2Fwith%3Fchars?slide=2')
  })

  it('never produces an invalid slide number', () => {
    expect(slideLink(LECTURE, 0)).toBe(`/lectures/${LECTURE}?slide=1`)
    expect(slideLink(LECTURE, -3)).toBe(`/lectures/${LECTURE}?slide=1`)
    expect(slideLink(LECTURE, 3.9)).toBe(`/lectures/${LECTURE}?slide=3`)
    expect(slideLink(LECTURE, Number.NaN)).toBe(`/lectures/${LECTURE}?slide=1`)
  })

  it('sends a question about one lecture to the Ask tutor tab of that lecture, and reads it back', () => {
    const path = tutorPath('course-1', { lectureId: LECTURE, ask: slideQuestion(7) })
    expect(path).toBe(`/lectures/${LECTURE}/tutor?ask=Explain+slide+7+in+simpler+terms.`)
    expect(readAsk(new URLSearchParams(path.split('?')[1]))).toBe('Explain slide 7 in simpler terms.')

    expect(tutorPath('course-1', { lectureId: LECTURE })).toBe(`/lectures/${LECTURE}/tutor`)
    expect(readAsk(new URLSearchParams())).toBe('')
    expect(slideQuestion(0)).toBe('Explain slide 1 in simpler terms.')
  })

  it('sends a question about the whole course to the course tutor', () => {
    expect(tutorPath('course-1')).toBe('/courses/course-1/tutor')
    expect(tutorPath('course-1', { lectureId: null, ask: '' })).toBe('/courses/course-1/tutor')
    expect(tutorPath('course-1', { ask: 'What matters most?' })).toBe('/courses/course-1/tutor?ask=What+matters+most%3F')
  })

  it('keeps a prefilled question within the length limit', () => {
    const path = tutorPath('c', { ask: 'x'.repeat(5000) })
    expect(readAsk(new URLSearchParams(path.split('?')[1]))).toHaveLength(MAX_QUESTION_CHARS)
    expect(readAsk(new URLSearchParams({ ask: 'y'.repeat(5000) }))).toHaveLength(MAX_QUESTION_CHARS)
  })
})

describe('scope and starter prompts', () => {
  it('asks about one lecture when one is chosen, otherwise the whole course', () => {
    expect(scopeFor('course-1', LECTURE)).toEqual({ type: 'lecture', lecture_id: LECTURE })
    expect(scopeFor('course-1', null)).toEqual({ type: 'course', course_id: 'course-1' })
  })

  it('suggests questions that fit the scope', () => {
    expect(starterPrompts('lecture', 12)).toContain('Explain slide 2 in simpler terms.')
    expect(starterPrompts('lecture', 1)).toContain('Explain slide 1 in simpler terms.')
    expect(starterPrompts('lecture')).toContain('What should I focus on when studying this lecture?')
    expect(starterPrompts('course').join(' ')).toMatch(/this course/)
    expect(starterPrompts('course').join(' ')).not.toMatch(/Explain slide/)
    for (const prompt of [...starterPrompts('lecture', 5), ...starterPrompts('course')]) {
      expect(prompt.length).toBeLessThanOrEqual(MAX_QUESTION_CHARS)
    }
  })
})

describe('citations', () => {
  it('drops repeats and malformed entries but keeps the order', () => {
    const messy = [cite(3), cite(1), cite(3), cite(3, OTHER, 'Queues'), null, 'x', { lecture_id: LECTURE }, cite(0), cite(2.5), { lecture_id: '', slide_number: 4 }]
    expect(uniqueCitations(messy)).toEqual([cite(3), cite(1), cite(3, OTHER, 'Queues')])
    expect(uniqueCitations(undefined)).toEqual([])
    expect(uniqueCitations([{ lecture_id: LECTURE, slide_number: 2 }])).toEqual([cite(2, LECTURE, '')])
  })

  it('labels a chip with the slide, and with the lecture when that is needed', () => {
    expect(citationLabel(cite(14), false)).toBe('Slide 14')
    expect(citationLabel(cite(14), true)).toBe('Markov Chains · Slide 14')
    expect(citationLabel(cite(14, LECTURE, ''), true)).toBe('Slide 14')
    const long = citationLabel(cite(2, LECTURE, 'A very long lecture title that would not fit on a phone screen'), true)
    expect(long).toBe('A very long lecture title that woul… · Slide 2')
  })

  it('names the lecture for whole-course questions and for mixed lectures', () => {
    expect(needsLectureNames([cite(1), cite(2)], 'lecture')).toBe(false)
    expect(needsLectureNames([cite(1), cite(2)], 'course')).toBe(true)
    expect(needsLectureNames([cite(1), cite(2, OTHER)], 'lecture')).toBe(true)
    expect(needsLectureNames([], undefined)).toBe(false)
  })
})

describe('history sent with a question', () => {
  const message = (role: TutorMessage['role'], content: string, citations?: TutorCitation[]): TutorMessage => ({
    id: `${role}-${content}`,
    role,
    content,
    citations,
  })

  it('sends the last 6 turns, with the slides each answer cited', () => {
    const messages: TutorMessage[] = []
    for (let i = 1; i <= 5; i++) {
      messages.push(message('user', `question ${i}`), message('assistant', `answer ${i}`, [cite(i), cite(i)]))
    }
    const history = historyForRequest(messages)
    expect(history).toHaveLength(6)
    expect(history.map((turn) => turn.content)).toEqual(['question 3', 'answer 3', 'question 4', 'answer 4', 'question 5', 'answer 5'])
    expect(history[0]).toEqual({ role: 'user', content: 'question 3' })
    expect(history[5]).toEqual({ role: 'assistant', content: 'answer 5', citations: [{ lecture_id: LECTURE, slide_number: 5 }] })
    expect(historyForRequest(messages, 2).map((turn) => turn.content)).toEqual(['question 5', 'answer 5'])
    expect(historyForRequest(messages, 0)).toEqual([])
    expect(historyForRequest(messages, 3)).toHaveLength(2) // whole exchanges only
  })

  it('trims long turns and skips questions that never got an answer', () => {
    const messages = [
      message('user', 'never answered'),
      message('user', 'q'.repeat(5000)),
      message('assistant', 'a'.repeat(5000)),
      message('assistant', 'stray answer'),
      message('user', 'still waiting'),
    ]
    const history = historyForRequest(messages)
    expect(history).toHaveLength(2)
    expect(history[0]!.content).toHaveLength(HISTORY_TURN_CHARS)
    expect(history[1]!.content).toHaveLength(HISTORY_TURN_CHARS)
    expect(history[1]!.citations).toEqual([])
    expect(historyForRequest([])).toEqual([])
  })
})

describe('questions left today', () => {
  const now = Date.parse('2026-03-01T23:30:00Z')

  it('trusts the number only for the UTC day it was reported on', () => {
    const conversation: Conversation = { messages: [], remaining: 12, remainingDay: '2026-03-01' }
    expect(utcDay(now)).toBe('2026-03-01')
    expect(remainingToday(conversation, now)).toBe(12)
    expect(remainingToday(conversation, now + 60 * 60 * 1000)).toBeNull() // after midnight UTC
    expect(remainingToday(EMPTY_CONVERSATION, now)).toBeNull()
  })

  it('words the counter', () => {
    expect(remainingLabel(null)).toBe('Up to 30 questions a day')
    expect(remainingLabel(29)).toBe('29 questions left today')
    expect(remainingLabel(1)).toBe('1 question left today')
    expect(remainingLabel(0)).toBe('No questions left today')
  })
})

describe('errors', () => {
  it('tells the cases apart that the chat shows differently', () => {
    expect(tutorErrorKind(new ApiError(429, 'tutor_limit_reached', 'x'))).toBe('limit')
    expect(tutorErrorKind(new ApiError(429, 'ai_budget_reached', 'x'))).toBe('budget')
    expect(tutorErrorKind(new ApiError(0, 'network_error', 'x'))).toBe('network')
    expect(tutorErrorKind(new ApiError(409, 'lecture_not_ready', 'x'))).toBe('not_ready')
    expect(tutorErrorKind(new ApiError(409, 'tutor_not_ready', 'x'))).toBe('not_ready')
    expect(tutorErrorKind(new ApiError(503, 'try_again', 'x'))).toBe('other')
    expect(tutorErrorKind(new Error('boom'))).toBe('other')
  })
})

describe('conversation storage', () => {
  const conversation: Conversation = {
    messages: [
      { id: '1', role: 'user', content: 'What is on slide 2?' },
      { id: '2', role: 'assistant', content: 'Bayes [Slide 2].', citations: [cite(2)], supported: true, scope: 'lecture' },
    ],
    remaining: 29,
    remainingDay: '2026-03-01',
  }

  it('keeps the conversation about a lecture apart from the one about its course', () => {
    const course = conversationKey({ type: 'course', course_id: 'course-1' })
    const lecture = conversationKey({ type: 'lecture', lecture_id: LECTURE })
    const other = conversationKey({ type: 'lecture', lecture_id: OTHER })
    expect(course).toBe('course-1')
    expect(new Set([course, lecture, other]).size).toBe(3)

    const store = fakeStore()
    saveConversation(lecture, conversation, store)
    expect(loadConversation(lecture, store)).toEqual(conversation)
    expect(loadConversation(course, store)).toEqual(EMPTY_CONVERSATION)
    expect(loadConversation(other, store)).toEqual(EMPTY_CONVERSATION)
  })

  it('saves per course and loads the same conversation back', () => {
    const store = fakeStore()
    saveConversation('course-1', conversation, store)
    expect([...store.data.keys()]).toEqual(['studypartner.tutor.course-1'])
    expect(loadConversation('course-1', store)).toEqual(conversation)
    expect(loadConversation('course-2', store)).toEqual(EMPTY_CONVERSATION)
  })

  it('removes the entry when the conversation is empty', () => {
    const store = fakeStore()
    saveConversation('course-1', conversation, store)
    saveConversation('course-1', EMPTY_CONVERSATION, store)
    expect(store.data.size).toBe(0)
  })

  it('keeps only the most recent messages', () => {
    const store = fakeStore()
    const many: TutorMessage[] = Array.from({ length: 200 }, (_, i) => ({ id: String(i), role: 'user', content: `m${i}` }))
    saveConversation('course-1', { ...conversation, messages: many }, store)
    const loaded = loadConversation('course-1', store)
    expect(loaded.messages).toHaveLength(60)
    expect(loaded.messages.at(-1)!.content).toBe('m199')
  })

  it('survives broken, blocked or missing storage', () => {
    expect(loadConversation('c', fakeStore({ 'studypartner.tutor.c': '{not json' }))).toEqual(EMPTY_CONVERSATION)
    expect(loadConversation('c', fakeStore({ 'studypartner.tutor.c': '"a string"' }))).toEqual(EMPTY_CONVERSATION)
    const odd = fakeStore({
      'studypartner.tutor.c': JSON.stringify({ messages: [{ id: '1', role: 'robot', content: 'x' }, 7, conversation.messages[0]], remaining: 'many' }),
    })
    expect(loadConversation('c', odd)).toEqual({ messages: [conversation.messages[0]], remaining: null, remainingDay: null })

    const blocked = {
      getItem: () => {
        throw new Error('SecurityError')
      },
      setItem: () => {
        throw new Error('QuotaExceededError')
      },
      removeItem: () => {
        throw new Error('SecurityError')
      },
    }
    expect(loadConversation('c', blocked)).toEqual(EMPTY_CONVERSATION)
    expect(() => saveConversation('c', conversation, blocked)).not.toThrow()
    expect(() => saveConversation('c', EMPTY_CONVERSATION, blocked)).not.toThrow()
    // No storage at all (as in these tests, which run outside a browser): still fine.
    expect(loadConversation('c', null)).toEqual(EMPTY_CONVERSATION)
    expect(() => saveConversation('c', conversation, null)).not.toThrow()
    expect(loadConversation('c')).toEqual(EMPTY_CONVERSATION)
  })
})

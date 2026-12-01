/**
 * Helpers for the AI tutor chat. Pure functions (storage is passed in), covered by tutor.test.ts.
 *
 * The conversation lives in the browser only: the server stores none of it
 * (docs/API.md, "AI tutor"). Each lecture and each course has its own, kept
 * for the current browser tab, and the last few turns are sent along with
 * each new question.
 */
import type { ChatTurn, ChatUsage, TutorCitation, TutorScope } from '@/api/types'
import { courseTutorPath, lecturePath } from './routes'

/** Limits from docs/API.md. The server enforces them too. */
export const MAX_QUESTION_CHARS = 1000
export const HISTORY_TURNS = 6
export const HISTORY_TURN_CHARS = 1200
/** Only used for wording before the first answer; the server reports the real number left. */
export const DEFAULT_DAILY_LIMIT = 30

const MAX_STORED_MESSAGES = 60
const STORAGE_PREFIX = 'studypartner.tutor.'

export type TutorMessage = {
  id: string
  role: 'user' | 'assistant'
  /** The question as typed, or the answer in Markdown + LaTeX. */
  content: string
  /** Assistant only. */
  citations?: TutorCitation[]
  supported?: boolean
  usage?: ChatUsage
  /** Assistant only: whether the question was about one lecture or the whole course. */
  scope?: TutorScope['type']
}

export type Conversation = {
  messages: TutorMessage[]
  /** Questions left today, as last reported by the server (null = not known yet). */
  remaining: number | null
  /** The UTC day (yyyy-mm-dd) that `remaining` belongs to. */
  remainingDay: string | null
}

export const EMPTY_CONVERSATION: Conversation = { messages: [], remaining: null, remainingDay: null }

/* ---------- Links ---------- */

/** Where a citation chip goes: the lecture's Slides tab, opened at that slide. */
export function slideLink(lectureId: string, slideNumber: number): string {
  return lecturePath(lectureId, 'slides', { slide: Math.max(1, Math.trunc(slideNumber) || 1) })
}

/**
 * Where to ask the tutor: a lecture's "Ask tutor" tab when a lecture is given,
 * otherwise the tutor for the whole course. A question can be typed in already.
 */
export function tutorPath(courseId: string, options: { lectureId?: string | null; ask?: string | null } = {}): string {
  const query = { ask: options.ask ? options.ask.slice(0, MAX_QUESTION_CHARS) : null }
  return options.lectureId ? lecturePath(options.lectureId, 'tutor', query) : courseTutorPath(courseId, query)
}

/** The question that came with a link made by `tutorPath` ("" when there is none). */
export function readAsk(params: URLSearchParams): string {
  return (params.get('ask') ?? '').slice(0, MAX_QUESTION_CHARS)
}

/** The question the Slides tab's "Ask about this slide" button types in. */
export function slideQuestion(slideNumber: number): string {
  return `Explain slide ${Math.max(1, Math.trunc(slideNumber) || 1)} in simpler terms.`
}

/* ---------- Scope ---------- */

export function scopeFor(courseId: string, lectureId: string | null): TutorScope {
  return lectureId ? { type: 'lecture', lecture_id: lectureId } : { type: 'course', course_id: courseId }
}

/**
 * The name a conversation is saved under. A course keeps the name it always
 * had (its id); a lecture's conversation is separate from its course's.
 */
export function conversationKey(scope: TutorScope): string {
  return scope.type === 'lecture' ? `lecture.${scope.lecture_id}` : scope.course_id
}

/** Example questions (SPEC section 2.7), worded for the chosen scope. */
export function starterPrompts(scope: TutorScope['type'], slideCount: number | null = null): string[] {
  if (scope === 'course') {
    return [
      'What should I focus on when studying this course?',
      'Explain how the lectures in this course relate to each other.',
      'What are the most important definitions so far?',
      'Give me a practice problem similar to an example from the slides.',
    ]
  }
  const slide = slideCount !== null && slideCount >= 2 ? 2 : 1
  return [
    'What should I focus on when studying this lecture?',
    `Explain slide ${slide} in simpler terms.`,
    'Give me another example of the main concept.',
    'What is the difference between the key definitions?',
  ]
}

/* ---------- Citations ---------- */

function isCitation(value: unknown): value is TutorCitation {
  if (!value || typeof value !== 'object') return false
  const { lecture_id, slide_number } = value as Partial<TutorCitation>
  return typeof lecture_id === 'string' && lecture_id !== '' && Number.isInteger(slide_number) && slide_number! >= 1
}

/** Drops malformed and repeated citations, keeping the order the tutor used. */
export function uniqueCitations(citations: readonly unknown[] | null | undefined): TutorCitation[] {
  const seen = new Set<string>()
  const result: TutorCitation[] = []
  for (const citation of citations ?? []) {
    if (!isCitation(citation)) continue
    const key = `${citation.lecture_id}#${citation.slide_number}`
    if (seen.has(key)) continue
    seen.add(key)
    result.push({
      lecture_id: citation.lecture_id,
      lecture_title: typeof citation.lecture_title === 'string' ? citation.lecture_title : '',
      slide_number: citation.slide_number,
    })
  }
  return result
}

/** True when the chips need the lecture's name: a whole-course question, or slides from several lectures. */
export function needsLectureNames(citations: readonly TutorCitation[], scope: TutorScope['type'] | undefined): boolean {
  return scope === 'course' || new Set(citations.map((c) => c.lecture_id)).size > 1
}

/** "Slide 14", or "Markov Chains · Slide 14" when the lecture has to be named. */
export function citationLabel(citation: TutorCitation, withLecture: boolean, maxTitle = 36): string {
  const slide = `Slide ${citation.slide_number}`
  const title = citation.lecture_title.trim()
  if (!withLecture || !title) return slide
  const short = title.length > maxTitle ? `${title.slice(0, maxTitle - 1).trimEnd()}…` : title
  return `${short} · ${slide}`
}

/* ---------- History sent with each question ---------- */

/**
 * The last turns of the conversation, in the shape POST /chat expects.
 * Only complete exchanges are sent (a question with its answer), each turn
 * trimmed, and assistant turns carry the slides they cited.
 */
export function historyForRequest(messages: readonly TutorMessage[], maxTurns = HISTORY_TURNS): ChatTurn[] {
  const turns: ChatTurn[] = []
  for (let i = 0; i + 1 < messages.length; i++) {
    const question = messages[i]!
    const answer = messages[i + 1]!
    if (question.role !== 'user' || answer.role !== 'assistant') continue
    turns.push({ role: 'user', content: question.content.slice(0, HISTORY_TURN_CHARS) })
    turns.push({
      role: 'assistant',
      content: answer.content.slice(0, HISTORY_TURN_CHARS),
      citations: uniqueCitations(answer.citations).map(({ lecture_id, slide_number }) => ({ lecture_id, slide_number })),
    })
    i++
  }
  const keep = maxTurns - (maxTurns % 2) // whole exchanges only
  return keep > 0 ? turns.slice(-keep) : []
}

/* ---------- Remaining questions ---------- */

export function utcDay(now: number = Date.now()): string {
  return new Date(now).toISOString().slice(0, 10)
}

/** Questions left today, or null when we have not been told yet (or the number is from an earlier day). */
export function remainingToday(conversation: Conversation, now: number = Date.now()): number | null {
  if (conversation.remaining === null || conversation.remainingDay !== utcDay(now)) return null
  return conversation.remaining
}

export function remainingLabel(remaining: number | null): string {
  if (remaining === null) return `Up to ${DEFAULT_DAILY_LIMIT} questions a day`
  if (remaining <= 0) return 'No questions left today'
  return `${remaining} question${remaining === 1 ? '' : 's'} left today`
}

/* ---------- Errors ---------- */

export type TutorErrorKind = 'limit' | 'budget' | 'network' | 'not_ready' | 'other'

/**
 * Sorts a failed request into the cases the chat shows differently.
 * Reads the `status` and `code` of an ApiError by shape rather than with
 * `instanceof`, so it keeps working if the bundler ever loads the error class twice.
 */
export function tutorErrorKind(error: unknown): TutorErrorKind {
  if (!error || typeof error !== 'object') return 'other'
  const { status, code } = error as { status?: unknown; code?: unknown }
  if (typeof status !== 'number' || typeof code !== 'string') return 'other'
  if (status === 0) return 'network'
  if (code === 'tutor_limit_reached') return 'limit'
  if (code === 'ai_budget_reached') return 'budget'
  if (code === 'lecture_not_ready' || code === 'tutor_not_ready') return 'not_ready'
  return 'other'
}

export const TUTOR_ERROR_TITLES: Record<TutorErrorKind, string> = {
  limit: 'You’ve used today’s tutor questions',
  budget: 'The tutor is paused for today',
  network: 'Can’t reach the tutor',
  not_ready: 'These slides aren’t ready yet',
  other: 'The tutor couldn’t answer',
}

/* ---------- Keeping the conversation for this browser tab ---------- */

type KeyValueStore = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

function sessionStore(): KeyValueStore | null {
  try {
    return globalThis.sessionStorage ?? null
  } catch {
    return null // storage is blocked (private mode, strict settings)
  }
}

function isMessage(value: unknown): value is TutorMessage {
  if (!value || typeof value !== 'object') return false
  const message = value as Partial<TutorMessage>
  return (
    typeof message.id === 'string' &&
    (message.role === 'user' || message.role === 'assistant') &&
    typeof message.content === 'string'
  )
}

/** The saved conversation under a `conversationKey`, or an empty one. Never throws. */
export function loadConversation(key: string, store: KeyValueStore | null = sessionStore()): Conversation {
  try {
    const raw = store?.getItem(STORAGE_PREFIX + key)
    if (!raw) return EMPTY_CONVERSATION
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return EMPTY_CONVERSATION
    const { messages, remaining, remainingDay } = parsed as Partial<Conversation>
    return {
      messages: Array.isArray(messages) ? messages.filter(isMessage) : [],
      remaining: typeof remaining === 'number' && Number.isFinite(remaining) ? remaining : null,
      remainingDay: typeof remainingDay === 'string' ? remainingDay : null,
    }
  } catch {
    return EMPTY_CONVERSATION
  }
}

/** Saves the conversation (the most recent messages only). Never throws: the chat works without storage. */
export function saveConversation(
  key: string,
  conversation: Conversation,
  store: KeyValueStore | null = sessionStore(),
): void {
  try {
    if (conversation.messages.length === 0 && conversation.remaining === null) {
      store?.removeItem(STORAGE_PREFIX + key)
      return
    }
    const trimmed = { ...conversation, messages: conversation.messages.slice(-MAX_STORED_MESSAGES) }
    store?.setItem(STORAGE_PREFIX + key, JSON.stringify(trimmed))
  } catch {
    // Storage is full or blocked: the conversation simply won't survive a reload.
  }
}

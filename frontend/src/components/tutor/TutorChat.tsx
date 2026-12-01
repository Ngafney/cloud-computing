import { AlertTriangle, ArrowUp, MessagesSquare, Presentation, RotateCcw, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '@/api/client'
import { errorMessage } from '@/api/errors'
import type { Lecture, TutorScope } from '@/api/types'
import { Markdown } from '@/components/Markdown'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/form'
import { Badge, Callout, Spinner } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import {
  citationLabel,
  conversationKey,
  EMPTY_CONVERSATION,
  historyForRequest,
  loadConversation,
  MAX_QUESTION_CHARS,
  needsLectureNames,
  readAsk,
  remainingLabel,
  remainingToday,
  saveConversation,
  slideLink,
  starterPrompts,
  TUTOR_ERROR_TITLES,
  tutorErrorKind,
  uniqueCitations,
  utcDay,
  type Conversation,
  type TutorErrorKind,
  type TutorMessage,
} from '@/lib/tutor'

type ChatError = { kind: TutorErrorKind; message: string }

function newId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `m-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

/* ---------- Messages ---------- */

function CitationChips({ message }: { message: TutorMessage }) {
  const citations = uniqueCitations(message.citations)
  if (citations.length === 0) return null
  const withLecture = needsLectureNames(citations, message.scope)
  return (
    <div className="mt-3 border-t border-border pt-3">
      <p className="text-xs font-medium uppercase tracking-wide text-subtle-foreground">
        {message.supported === false ? 'Related slides' : 'Sources'}
      </p>
      <ul className="mt-1.5 flex flex-wrap gap-1.5">
        {citations.map((citation) => (
          <li key={`${citation.lecture_id}#${citation.slide_number}`} className="min-w-0">
            <Link
              to={slideLink(citation.lecture_id, citation.slide_number)}
              title={`Open ${citation.lecture_title || 'the lecture'} at slide ${citation.slide_number}`}
              className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-border bg-subtle px-2.5 py-1 text-xs font-medium text-accent transition-colors hover:border-border-strong hover:bg-muted"
            >
              <Presentation className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="truncate">{citationLabel(citation, withLecture)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

function MessageBubble({ message }: { message: TutorMessage }) {
  if (message.role === 'user') {
    return (
      <li className="flex justify-end">
        <div className="max-w-[88%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-primary px-3.5 py-2 text-sm leading-relaxed text-primary-foreground sm:max-w-[75%]">
          <span className="sr-only">You asked: </span>
          {message.content}
        </div>
      </li>
    )
  }

  const unsupported = message.supported === false
  return (
    <li className="flex gap-3">
      <div
        className="mt-0.5 hidden h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent sm:flex"
        aria-hidden="true"
      >
        <Sparkles className="h-3.5 w-3.5" />
      </div>
      <div
        className={cn(
          'min-w-0 flex-1 rounded-xl border bg-surface px-4 py-3',
          unsupported ? 'border-warning/40' : 'border-border',
        )}
      >
        <span className="sr-only">The tutor answered: </span>
        {unsupported && (
          <div className="mb-3 flex gap-2.5 rounded-lg bg-warning-soft px-3 py-2 text-[13px]" role="note">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden="true" />
            <p className="text-foreground">
              <span className="font-semibold">Not from your lecture materials.</span>{' '}
              <span className="text-muted-foreground">
                The tutor couldn’t find this in your slides. Treat it as general knowledge and check it.
              </span>
            </p>
          </div>
        )}
        <Markdown compact>{message.content}</Markdown>
        <CitationChips message={message} />
      </div>
    </li>
  )
}

function Thinking() {
  return (
    <li className="flex gap-3" aria-live="polite">
      <div
        className="mt-0.5 hidden h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent sm:flex"
        aria-hidden="true"
      >
        <Sparkles className="h-3.5 w-3.5" />
      </div>
      <div className="rounded-xl border border-border bg-surface px-4 py-3">
        <Spinner label="Thinking… looking through your slides" />
      </div>
    </li>
  )
}

/* ---------- The chat ---------- */

type TutorChatProps = {
  /** What the questions are about: one lecture, or a whole course. */
  scope: TutorScope
  /** The lecture being asked about. Only used to word the example questions. */
  lecture?: Pick<Lecture, 'slide_count'>
  /** A short line under the top row, for example that a lecture is still being processed. */
  note?: ReactNode
}

/**
 * A conversation with the AI tutor about one lecture or a whole course.
 * Answers cite the slides they come from. A link can bring a question with it
 * (`?ask=`), which is typed into the box, ready to send.
 *
 * Give it a `key` that changes with the scope, so each lecture and course gets its own conversation.
 */
export default function TutorChat({ scope, lecture, note }: TutorChatProps) {
  const storageKey = conversationKey(scope)
  const aboutLecture = scope.type === 'lecture'
  const [searchParams, setSearchParams] = useSearchParams()
  // Read once, when the chat opens: a link may bring a question with it.
  const [initialAsk] = useState(() => readAsk(searchParams))
  const [conversation, setConversation] = useState<Conversation>(() => loadConversation(storageKey))
  const [input, setInput] = useState(initialAsk)
  const [thinking, setThinking] = useState(false)
  const [error, setError] = useState<ChatError | null>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const requestRef = useRef<AbortController | null>(null)

  const remaining = remainingToday(conversation)
  const outOfQuestions = remaining !== null && remaining <= 0
  const messages = conversation.messages

  // The question that came with the link has been put in the box: take it out of the address.
  useEffect(() => {
    if (!searchParams.has('ask')) return
    setSearchParams(
      (previous) => {
        const params = new URLSearchParams(previous)
        params.delete('ask')
        return params
      },
      { replace: true },
    )
  }, [searchParams, setSearchParams])

  useEffect(() => {
    if (initialAsk) inputRef.current?.focus()
  }, [initialAsk])

  useEffect(() => saveConversation(storageKey, conversation), [storageKey, conversation])
  useEffect(() => () => requestRef.current?.abort(), [])

  // Keep the newest message in view.
  useEffect(() => {
    if (messages.length > 0 || thinking) endRef.current?.scrollIntoView({ block: 'end', behavior: 'smooth' })
  }, [messages.length, thinking])

  // Grow the box with the text, up to a few lines.
  useEffect(() => {
    const box = inputRef.current
    if (!box) return
    box.style.height = 'auto'
    box.style.height = `${Math.min(box.scrollHeight, 168)}px`
  }, [input])

  const send = async (text: string) => {
    const question = text.trim()
    if (!question || thinking || question.length > MAX_QUESTION_CHARS) return
    const asked: TutorMessage = { id: newId(), role: 'user', content: question }
    const history = historyForRequest(messages)
    const controller = new AbortController()
    requestRef.current = controller
    setError(null)
    setThinking(true)
    setInput('')
    setConversation((current) => ({ ...current, messages: [...current.messages, asked] }))
    try {
      const reply = await api.askTutor({ question, scope, history }, controller.signal)
      const answer: TutorMessage = {
        id: newId(),
        role: 'assistant',
        content: reply.answer,
        citations: uniqueCitations(reply.citations),
        supported: reply.supported,
        usage: reply.usage,
        scope: scope.type,
      }
      setConversation((current) => ({
        messages: [...current.messages, answer],
        remaining: reply.remaining_today,
        remainingDay: utcDay(),
      }))
    } catch (failure) {
      if (controller.signal.aborted) return
      const kind = tutorErrorKind(failure)
      // Nothing was answered: take the question back out of the list and into the box, ready to resend.
      setConversation((current) => ({
        ...current,
        messages: current.messages.filter((m) => m.id !== asked.id),
        ...(kind === 'limit' ? { remaining: 0, remainingDay: utcDay() } : {}),
      }))
      setInput(question)
      setError({ kind, message: errorMessage(failure) })
    } finally {
      if (requestRef.current === controller) requestRef.current = null
      setThinking(false)
    }
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    void send(input)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter sends, Shift+Enter starts a new line. Leave Enter alone while an input method is composing.
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    void send(input)
  }

  const clear = () => {
    requestRef.current?.abort()
    setError(null)
    // Keep the number of questions left: clearing the screen does not give any back.
    setConversation((current) => ({ ...EMPTY_CONVERSATION, remaining: current.remaining, remainingDay: current.remainingDay }))
    inputRef.current?.focus()
  }

  const tooLong = input.length > MAX_QUESTION_CHARS
  const prompts = starterPrompts(scope.type, lecture?.slide_count ?? null)

  return (
    <div className="mx-auto flex max-w-3xl flex-col">
      <div className="flex min-h-8 items-center justify-between gap-2">
        <Badge tone={outOfQuestions ? 'danger' : remaining !== null && remaining <= 5 ? 'warning' : 'neutral'}>
          {remainingLabel(remaining)}
        </Badge>
        {messages.length > 0 && (
          <Button variant="ghost" size="sm" onClick={clear}>
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            New chat
          </Button>
        )}
      </div>
      {note && <p className="mt-2 text-[13px] text-muted-foreground">{note}</p>}

      {messages.length === 0 && !thinking ? (
        <section aria-labelledby="tutor-intro" className="mt-4 rounded-xl border border-dashed border-border-strong/60 px-5 py-8 sm:px-8">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-accent-soft text-accent">
            <MessagesSquare className="h-5 w-5" aria-hidden="true" />
          </div>
          <h2 id="tutor-intro" className="mt-4 text-[15px] font-semibold text-foreground">
            Ask anything about {aboutLecture ? 'this lecture' : 'this course'}
          </h2>
          <p className="mt-1 max-w-xl text-sm text-muted-foreground">
            The tutor answers from your own slides and shows which slide each answer comes from. If your slides
            don’t cover something, it says so.
          </p>
          <ul className="mt-5 grid gap-2 sm:grid-cols-2">
            {prompts.map((prompt) => (
              <li key={prompt}>
                <button
                  type="button"
                  onClick={() => void send(prompt)}
                  disabled={outOfQuestions}
                  className="h-full w-full rounded-lg border border-border bg-surface px-3 py-2.5 text-left text-[13px] text-foreground transition-colors hover:border-border-strong hover:bg-muted disabled:pointer-events-none disabled:opacity-50"
                >
                  {prompt}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        <ol className="mt-4 space-y-4" role="log" aria-label="Conversation with the tutor">
          {messages.map((message) => (
            <MessageBubble key={message.id} message={message} />
          ))}
          {thinking && <Thinking />}
        </ol>
      )}

      <div ref={endRef} className="h-4" aria-hidden="true" />

      <div className="sticky bottom-0 -mx-4 border-t border-border bg-background px-4 pb-3 pt-3 sm:-mx-2 sm:px-2">
        {error && (
          <Callout
            tone={error.kind === 'limit' || error.kind === 'budget' || error.kind === 'not_ready' ? 'warning' : 'danger'}
            title={TUTOR_ERROR_TITLES[error.kind]}
            className="mb-3"
            action={
              error.kind === 'network' || error.kind === 'other' ? (
                <Button variant="secondary" size="sm" onClick={() => void send(input)} disabled={!input.trim()}>
                  Try again
                </Button>
              ) : undefined
            }
          >
            {error.message}
          </Callout>
        )}
        <form onSubmit={onSubmit} className="flex items-end gap-2">
          <label htmlFor="tutor-question" className="sr-only">
            Your question
          </label>
          <Textarea
            ref={inputRef}
            id="tutor-question"
            rows={1}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder={aboutLecture ? 'Ask about this lecture…' : 'Ask about this course…'}
            aria-invalid={tooLong}
            aria-describedby="tutor-hint"
            enterKeyHint="send"
            className="max-h-[168px] min-h-[40px] resize-none"
          />
          <Button
            type="submit"
            size="md"
            loading={thinking}
            disabled={!input.trim() || tooLong || outOfQuestions}
            aria-label="Send question"
            className="h-10 px-3"
          >
            {!thinking && <ArrowUp className="h-4 w-4" aria-hidden="true" />}
            <span className="hidden sm:inline">Send</span>
          </Button>
        </form>
        <p id="tutor-hint" className={cn('mt-1.5 text-xs', tooLong ? 'font-medium text-danger' : 'text-subtle-foreground')}>
          {tooLong
            ? `Questions can be up to ${MAX_QUESTION_CHARS.toLocaleString('en-US')} characters. This one has ${input.length.toLocaleString('en-US')}.`
            : 'Enter to send · Shift+Enter for a new line · AI-written: check anything important against your slides.'}
        </p>
      </div>
    </div>
  )
}

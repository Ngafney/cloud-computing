import { useId, useState, type FormEvent } from 'react'
import { errorMessage } from '@/api/errors'
import { useSubmitQuiz } from '@/api/studyQueries'
import type { Quiz, QuizAnswer, QuizQuestion } from '@/api/studyTypes'
import type { Lecture } from '@/api/types'
import { Markdown } from '@/components/Markdown'
import { Button } from '@/components/ui/button'
import { Input, Textarea } from '@/components/ui/form'
import { Badge, Callout, Card } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { answeredCount, buildSubmission, QUESTION_TYPE_LABELS, type DraftAnswers } from '@/lib/quiz'

type QuizRunnerProps = {
  lecture: Lecture
  /** A "ready" quiz. */
  quiz: Quiz
  isRetake: boolean
  onSubmitted: () => void
  /** Shown as "Back to results" while retaking. */
  onCancelRetake?: () => void
}

const optionClasses = (checked: boolean) =>
  cn(
    'flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 text-sm transition-colors',
    'has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[hsl(var(--ring))]',
    checked ? 'border-primary bg-accent-soft/60' : 'border-border hover:bg-muted/60',
  )

const radioClasses = 'mt-[3px] h-4 w-4 shrink-0 cursor-pointer accent-[hsl(var(--primary))]'

/** Taking a quiz: every question on one scrollable page, then one Submit. */
export function QuizRunner({ lecture, quiz, isRetake, onSubmitted, onCancelRetake }: QuizRunnerProps) {
  const submit = useSubmitQuiz(lecture.lecture_id, quiz.quiz_id)
  const [draft, setDraft] = useState<DraftAnswers>({})
  /** Set after a submit attempt, so "that is not a number" only appears once it matters. */
  const [checked, setChecked] = useState(false)
  const formId = useId()

  const { questions } = quiz
  const answered = answeredCount(questions, draft)
  const submission = buildSubmission(questions, draft)
  const invalid = new Set(checked ? submission.invalid : [])
  const inputId = (questionId: string) => `${formId}-${questionId}`

  const setAnswer = (questionId: string, value: QuizAnswer) => {
    setDraft((current) => ({ ...current, [questionId]: value }))
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    setChecked(true)
    const firstInvalid = submission.invalid[0]
    if (firstInvalid) {
      document.getElementById(inputId(firstInvalid))?.focus()
      return
    }
    submit.mutate({ answers: submission.answers }, { onSuccess: onSubmitted })
  }

  return (
    <form onSubmit={onSubmit} aria-label="Practice quiz" noValidate>
      {!isRetake && (quiz.requested_count ?? 0) > questions.length && (
        <Callout className="mb-4" title={`${questions.length} of ${quiz.requested_count} questions`}>
          This lecture only had material for {questions.length} good, different questions at this level, so the
          quiz is shorter than you asked for. Try another difficulty or more question types for extra practice.
        </Callout>
      )}
      {isRetake && (
        <Callout className="mb-4" title="Retaking this quiz">
          Same questions, fresh answers. Your best score is kept.
        </Callout>
      )}

      <ol className="space-y-4">
        {questions.map((question, index) => (
          <li key={question.question_id}>
            <QuestionCard
              number={index + 1}
              question={question}
              value={draft[question.question_id]}
              onChange={(value) => setAnswer(question.question_id, value)}
              inputId={inputId(question.question_id)}
              invalid={invalid.has(question.question_id)}
              disabled={submit.isPending}
            />
          </li>
        ))}
      </ol>

      {submit.isError && (
        <Callout tone="danger" className="mt-4" title="Your answers couldn’t be submitted">
          {errorMessage(submit.error)} Nothing was lost: try again.
        </Callout>
      )}

      {/* Stays in view while scrolling, so progress and Submit are always at hand. */}
      <div className="sticky bottom-0 z-10 -mx-4 mt-5 border-t border-border bg-background/95 px-4 py-3 backdrop-blur sm:mx-0 sm:rounded-b-lg sm:px-1">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <p className="text-sm text-muted-foreground" aria-live="polite">
            <span className="font-medium tabular-nums text-foreground">
              {answered} of {questions.length}
            </span>{' '}
            answered
            {answered < questions.length && <span className="hidden sm:inline"> · blank answers count as wrong</span>}
          </p>
          <div className="flex items-center gap-2">
            {onCancelRetake && (
              <Button variant="ghost" onClick={onCancelRetake} disabled={submit.isPending}>
                Back to results
              </Button>
            )}
            <Button type="submit" loading={submit.isPending}>
              Submit quiz
            </Button>
          </div>
        </div>
      </div>
    </form>
  )
}

type QuestionCardProps = {
  number: number
  question: QuizQuestion
  value: QuizAnswer | undefined
  onChange: (value: QuizAnswer) => void
  inputId: string
  invalid: boolean
  disabled: boolean
}

function QuestionCard({ number, question, value, onChange, inputId, invalid, disabled }: QuestionCardProps) {
  const promptId = `${inputId}-prompt`
  const errorId = `${inputId}-error`
  const { type } = question

  return (
    <Card className="p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[13px] font-semibold text-muted-foreground">Question {number}</h3>
        <Badge>{QUESTION_TYPE_LABELS[type]}</Badge>
      </div>
      <div id={promptId} className="mt-2">
        <Markdown compact className="text-[15px]">
          {question.prompt}
        </Markdown>
      </div>

      <div className="mt-3.5">
        {type === 'multiple_choice' && (
          <div role="radiogroup" aria-labelledby={promptId} className="space-y-2">
            {(question.choices ?? []).map((choice, choiceIndex) => (
              <label key={choiceIndex} className={optionClasses(value === choiceIndex)}>
                <input
                  type="radio"
                  name={inputId}
                  className={radioClasses}
                  checked={value === choiceIndex}
                  onChange={() => onChange(choiceIndex)}
                  disabled={disabled}
                />
                <Markdown compact className="min-w-0 flex-1">
                  {choice}
                </Markdown>
              </label>
            ))}
          </div>
        )}

        {type === 'true_false' && (
          <div role="radiogroup" aria-labelledby={promptId} className="grid max-w-sm grid-cols-2 gap-2">
            {[true, false].map((option) => (
              <label key={String(option)} className={optionClasses(value === option)}>
                <input
                  type="radio"
                  name={inputId}
                  className={radioClasses}
                  checked={value === option}
                  onChange={() => onChange(option)}
                  disabled={disabled}
                />
                {option ? 'True' : 'False'}
              </label>
            ))}
          </div>
        )}

        {type === 'computational' && (
          <div className="max-w-xs">
            <Input
              id={inputId}
              inputMode="decimal"
              autoComplete="off"
              placeholder="Your answer (a number)"
              aria-labelledby={promptId}
              aria-invalid={invalid}
              aria-describedby={invalid ? errorId : undefined}
              value={typeof value === 'string' ? value : ''}
              onChange={(event) => onChange(event.target.value)}
              disabled={disabled}
            />
            {invalid && (
              <p id={errorId} role="alert" className="mt-1.5 text-[13px] font-medium text-danger">
                Enter a plain number, for example 0.25 or 12.
              </p>
            )}
          </div>
        )}

        {(type === 'short_answer' || type === 'conceptual') && (
          <div>
            <Textarea
              id={inputId}
              rows={type === 'conceptual' ? 4 : 3}
              maxLength={4000}
              placeholder="Write your answer in your own words"
              aria-labelledby={promptId}
              value={typeof value === 'string' ? value : ''}
              onChange={(event) => onChange(event.target.value)}
              disabled={disabled}
            />
            <p className="mt-1.5 text-[13px] text-muted-foreground">
              After you submit, you compare it with a model answer and mark it yourself.
            </p>
          </div>
        )}
      </div>
    </Card>
  )
}

import { ChevronRight, Clock, ListChecks, Loader2, Sparkles } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { errorMessage } from '@/api/errors'
import { useCreateQuiz, useQuizzes } from '@/api/studyQueries'
import type { QuestionType, QuizDifficulty, QuizSummary } from '@/api/studyTypes'
import type { Lecture } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Field, Select } from '@/components/ui/form'
import { Badge, Callout, Card, SectionTitle, Skeleton } from '@/components/ui/primitives'
import { cn } from '@/lib/cn'
import { formatRelative } from '@/lib/format'
import {
  DIFFICULTIES,
  DIFFICULTY_HELP,
  DIFFICULTY_LABELS,
  formatPercent,
  isSelfGraded,
  QUESTION_COUNTS,
  QUESTION_TYPE_LABELS,
  QUESTION_TYPES,
  quizTitle,
  toggleType,
  typesLabel,
} from '@/lib/quiz'

type QuizHomeProps = {
  lecture: Lecture
  /** Open a quiz (to take it, or to look at its results). */
  onOpen: (quizId: string) => void
}

/**
 * The "new quiz" form next to the lecture's quizzes.
 *
 * Quizzes can be asked for one after another, also while an earlier one is
 * still being written, and also before the lecture has finished processing:
 * such a quiz waits in the list and starts by itself when the lecture is ready.
 */
export function QuizHome({ lecture, onOpen }: QuizHomeProps) {
  const quizzes = useQuizzes(lecture.lecture_id)
  const create = useCreateQuiz(lecture.lecture_id)
  const [difficulty, setDifficulty] = useState<QuizDifficulty>('medium')
  const [count, setCount] = useState(10)
  const [types, setTypes] = useState<QuestionType[]>(QUESTION_TYPES)
  const lectureReady = lecture.status === 'completed'

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate(
      { difficulty, count, types },
      {
        onSuccess: (created) => {
          // A quiz that has to wait for the lecture just joins the list: there is nothing to open yet.
          if (created.status !== 'queued') onOpen(created.quiz_id)
        },
      },
    )
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,6fr)_minmax(0,5fr)]">
      <Card className="p-5 sm:p-6">
        <form onSubmit={onSubmit} aria-labelledby="new-quiz-heading" className="space-y-5">
          <div>
            <SectionTitle>
              <span id="new-quiz-heading">New practice quiz</span>
            </SectionTitle>
            <p className="mt-1 text-sm text-muted-foreground">
              Questions are written from <span className="font-medium text-foreground">{lecture.title}</span>.
              After you submit, you get the answers, explanations and the slides to revisit.
            </p>
          </div>

          <fieldset>
            <legend className="text-[13px] font-medium text-foreground">Difficulty</legend>
            <div className="mt-1.5 grid grid-cols-3 gap-2">
              {DIFFICULTIES.map((level) => (
                <label
                  key={level}
                  className={cn(
                    'cursor-pointer select-none rounded-md border px-3 py-2 text-center text-sm font-medium transition-colors',
                    'has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[hsl(var(--ring))]',
                    difficulty === level
                      ? 'border-primary bg-accent-soft text-accent'
                      : 'border-border-strong/70 bg-surface text-foreground hover:bg-muted',
                  )}
                >
                  <input
                    type="radio"
                    name="difficulty"
                    value={level}
                    checked={difficulty === level}
                    onChange={() => setDifficulty(level)}
                    className="sr-only"
                  />
                  {DIFFICULTY_LABELS[level]}
                </label>
              ))}
            </div>
            <p className="mt-1.5 text-[13px] text-muted-foreground">{DIFFICULTY_HELP[difficulty]}</p>
          </fieldset>

          <Field label="Number of questions" className="max-w-[12rem]">
            {(ids) => (
              <Select {...ids} value={count} onChange={(event) => setCount(Number(event.target.value))}>
                {QUESTION_COUNTS.map((option) => (
                  <option key={option} value={option}>
                    {option} questions
                  </option>
                ))}
              </Select>
            )}
          </Field>

          <fieldset>
            <legend className="text-[13px] font-medium text-foreground">Question types</legend>
            <div className="mt-1.5 grid gap-x-4 gap-y-1 sm:grid-cols-2">
              {QUESTION_TYPES.map((type) => {
                const checked = types.includes(type)
                return (
                  <label key={type} className="flex cursor-pointer select-none items-start gap-2.5 py-1 text-sm">
                    <input
                      type="checkbox"
                      className="mt-0.5 h-4 w-4 cursor-pointer rounded accent-[hsl(var(--primary))]"
                      checked={checked}
                      // At least one type has to stay selected.
                      disabled={checked && types.length === 1}
                      onChange={() => setTypes((current) => toggleType(current, type))}
                    />
                    <span>
                      {QUESTION_TYPE_LABELS[type]}
                      {isSelfGraded(type) && (
                        <span className="block text-xs text-muted-foreground">You mark these yourself</span>
                      )}
                    </span>
                  </label>
                )
              })}
            </div>
          </fieldset>

          {!lectureReady && (
            <Callout tone="info" title="This lecture isn’t ready yet">
              You can set up quizzes now. Each one will start automatically when the lecture finishes
              processing, and you will find it in the list.
            </Callout>
          )}

          {create.isError && (
            <Callout tone="danger" title="The quiz couldn’t be started">
              {errorMessage(create.error)}
            </Callout>
          )}

          {create.isSuccess && create.data.status === 'queued' && !create.isPending && (
            <p role="status" className="text-[13px] font-medium text-success">
              Added. It will be written when the lecture is ready. You can add another one.
            </p>
          )}

          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <Button type="submit" loading={create.isPending}>
              {!create.isPending && <Sparkles className="h-4 w-4" aria-hidden="true" />}
              Generate quiz
            </Button>
            <p className="text-[13px] text-muted-foreground">Up to 10 new quizzes a day.</p>
          </div>
        </form>
      </Card>

      <section aria-labelledby="past-quizzes-heading">
        <SectionTitle className="mb-3">
          <span id="past-quizzes-heading">Your quizzes</span>
        </SectionTitle>

        {quizzes.isLoading && (
          <Card className="divide-y divide-border" aria-busy="true" aria-label="Loading quizzes">
            {[0, 1].map((row) => (
              <div key={row} className="space-y-2 px-4 py-3.5">
                <Skeleton className="h-4 w-1/2" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            ))}
          </Card>
        )}

        {quizzes.isError && (
          <Callout
            tone="danger"
            title="We couldn’t load your quizzes"
            action={
              <Button variant="secondary" size="sm" onClick={() => quizzes.refetch()}>
                Try again
              </Button>
            }
          >
            {errorMessage(quizzes.error)}
          </Callout>
        )}

        {quizzes.isSuccess && quizzes.data.length === 0 && (
          <div className="flex flex-col items-center rounded-xl border border-dashed border-border-strong/60 px-6 py-10 text-center">
            <ListChecks className="h-5 w-5 text-muted-foreground" aria-hidden="true" />
            <p className="mt-3 text-sm font-medium text-foreground">No quizzes for this lecture yet</p>
            <p className="mt-1 max-w-xs text-[13px] text-muted-foreground">
              Quizzes you generate are kept here, with your best score, so you can retake them later.
            </p>
          </div>
        )}

        {quizzes.isSuccess && quizzes.data.length > 0 && (
          <Card>
            <ul className="divide-y divide-border">
              {quizzes.data.map((quiz) => (
                <li key={quiz.quiz_id}>
                  <button
                    type="button"
                    onClick={() => onOpen(quiz.quiz_id)}
                    className="flex w-full items-center gap-3 px-4 py-3.5 text-left transition-colors first:rounded-t-xl last:rounded-b-xl hover:bg-muted/60"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                        <span className="text-[15px] font-medium text-foreground">{quizTitle(quiz)}</span>
                        <QuizStatusBadge quiz={quiz} />
                      </span>
                      <span className="mt-0.5 block truncate text-[13px] text-muted-foreground">
                        {typesLabel(quiz.types)} · {formatRelative(quiz.created_at)}
                      </span>
                    </span>
                    <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </section>
    </div>
  )
}

function QuizStatusBadge({ quiz }: { quiz: QuizSummary }) {
  if (quiz.status === 'queued') {
    return (
      <Badge>
        <Clock className="h-3 w-3" aria-hidden="true" />
        Waiting for the lecture
      </Badge>
    )
  }
  if (quiz.status === 'generating') {
    return (
      <Badge tone="accent">
        <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
        Being written
      </Badge>
    )
  }
  if (quiz.status === 'failed') return <Badge tone="danger">Failed</Badge>
  if (quiz.best_score === null) return <Badge>Not taken yet</Badge>
  return <Badge tone={quiz.best_score >= 70 ? 'success' : 'neutral'}>Best {formatPercent(quiz.best_score)}</Badge>
}

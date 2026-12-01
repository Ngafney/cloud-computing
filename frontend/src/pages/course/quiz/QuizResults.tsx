import { Check, CircleHelp, RotateCcw, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { errorMessage } from '@/api/errors'
import { useSelfGradeQuiz } from '@/api/studyQueries'
import type { Quiz, QuizQuestion, QuizQuestionResult, QuizResult } from '@/api/studyTypes'
import type { Lecture } from '@/api/types'
import { Markdown } from '@/components/Markdown'
import { SlideChips } from '@/components/study/SlideChips'
import { Button, buttonClasses } from '@/components/ui/button'
import { Badge, Card, Progress } from '@/components/ui/primitives'
import { useToast } from '@/components/ui/toast'
import { cn } from '@/lib/cn'
import { formatDateTime } from '@/lib/format'
import {
  answerText,
  isSelfGraded,
  QUESTION_TYPE_LABELS,
  RESULT_LABELS,
  resultTone,
  summarizeScore,
  toleranceLabel,
  type ResultTone,
} from '@/lib/quiz'

type QuizResultsProps = {
  lecture: Lecture
  quiz: Quiz
  /** The graded attempt to show. */
  result: QuizResult
  onRetake: () => void
  onClose: () => void
}

const toneBorder: Record<ResultTone, string> = {
  correct: 'border-l-success',
  incorrect: 'border-l-danger',
  pending: 'border-l-warning',
}

/** After submitting: the score, then every question with the right answer, why, and where to look. */
export function QuizResults({ lecture, quiz, result, onRetake, onClose }: QuizResultsProps) {
  const selfGrade = useSelfGradeQuiz(lecture.lecture_id, quiz.quiz_id)
  const toast = useToast()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const questions = new Map(quiz.questions.map((question) => [question.question_id, question]))
  const summary = summarizeScore(result.score)

  // Coming from the Submit button at the bottom of a long page: bring the score into view.
  useEffect(() => {
    headingRef.current?.scrollIntoView({ block: 'center' })
    headingRef.current?.focus({ preventScroll: true })
  }, [result.attempt_id])

  const mark = (questionId: string, correct: boolean) => {
    selfGrade.mutate(
      { self_grades: { [questionId]: correct }, attempt_id: result.attempt_id },
      { onError: (error) => toast.error('Your mark couldn’t be saved', errorMessage(error)) },
    )
  }
  const savingId = selfGrade.isPending ? Object.keys(selfGrade.variables?.self_grades ?? {})[0] : undefined

  return (
    <div>
      <Card className="p-5 sm:p-6">
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
          <div>
            <h3
              ref={headingRef}
              tabIndex={-1}
              className="text-[13px] font-semibold uppercase tracking-wider text-muted-foreground focus:outline-none"
            >
              Your score
            </h3>
            <p className="mt-1 flex items-baseline gap-3">
              <span className="text-4xl font-semibold tabular-nums tracking-tight text-foreground">
                {summary.headline}
              </span>
              <span className="text-lg font-medium tabular-nums text-muted-foreground">{summary.percent}</span>
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={onRetake}>
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              Retake quiz
            </Button>
            <Button onClick={onClose}>New quiz</Button>
          </div>
        </div>
        <Progress value={result.score.percent} label={`Score: ${summary.percent}`} className="mt-4" />
        <p className="mt-3 text-[13px] text-muted-foreground">
          {result.score.correct} correct · {result.score.incorrect} incorrect
          {result.score.pending > 0 ? ` · ${result.score.pending} to mark` : ''} · Submitted{' '}
          {formatDateTime(result.submitted_at)}
          {quiz.attempt_count > 1 ? ` · Attempt ${quiz.attempt_count}` : ''}
        </p>
        {summary.note && (
          <p role="status" className="mt-2 text-sm font-medium text-warning">
            {summary.note}
          </p>
        )}
      </Card>

      <ol className="mt-4 space-y-4">
        {result.results.map((entry, index) => (
          <li key={entry.question_id}>
            <ResultCard
              number={index + 1}
              lectureId={lecture.lecture_id}
              question={questions.get(entry.question_id)}
              result={entry}
              onMark={(correct) => mark(entry.question_id, correct)}
              saving={savingId === entry.question_id}
            />
          </li>
        ))}
      </ol>

      <p className="mt-5 text-[13px] text-muted-foreground">
        AI-written questions and explanations: check anything important against your slides.
      </p>
    </div>
  )
}

function ToneBadge({ tone }: { tone: ResultTone }) {
  if (tone === 'correct') {
    return (
      <Badge tone="success">
        <Check className="h-3 w-3" aria-hidden="true" />
        {RESULT_LABELS.correct}
      </Badge>
    )
  }
  if (tone === 'incorrect') {
    return (
      <Badge tone="danger">
        <X className="h-3 w-3" aria-hidden="true" />
        {RESULT_LABELS.incorrect}
      </Badge>
    )
  }
  return (
    <Badge tone="warning">
      <CircleHelp className="h-3 w-3" aria-hidden="true" />
      {RESULT_LABELS.pending}
    </Badge>
  )
}

type ResultCardProps = {
  number: number
  lectureId: string
  question: QuizQuestion | undefined
  result: QuizQuestionResult
  onMark: (correct: boolean) => void
  saving: boolean
}

function ResultCard({ number, lectureId, question, result, onMark, saving }: ResultCardProps) {
  const tone = resultTone(result)
  const { type } = result
  const choices = question?.choices
  const yours = answerText(type, result.your_answer, choices)
  const correct = answerText(type, result.correct_answer, choices)
  const selfGraded = isSelfGraded(type)

  return (
    <Card className={cn('border-l-4 p-4 sm:p-5', toneBorder[tone])}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[13px] font-semibold text-muted-foreground">Question {number}</h3>
        <Badge>{QUESTION_TYPE_LABELS[type]}</Badge>
        <ToneBadge tone={tone} />
      </div>
      {question && (
        <Markdown compact className="mt-2 text-[15px]">
          {question.prompt}
        </Markdown>
      )}

      {type === 'multiple_choice' && choices ? (
        <ul className="mt-3.5 space-y-2" aria-label="Choices">
          {choices.map((choice, index) => {
            const isCorrect = index === result.correct_answer
            const isYours = index === result.your_answer
            return (
              <li
                key={index}
                className={cn(
                  'flex items-start gap-3 rounded-lg border px-3 py-2.5 text-sm',
                  isCorrect
                    ? 'border-success/40 bg-success-soft'
                    : isYours
                      ? 'border-danger/40 bg-danger-soft'
                      : 'border-border',
                )}
              >
                <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center">
                  {isCorrect && <Check className="h-4 w-4 text-success" aria-hidden="true" />}
                  {!isCorrect && isYours && <X className="h-4 w-4 text-danger" aria-hidden="true" />}
                </span>
                <Markdown compact className="min-w-0 flex-1">
                  {choice}
                </Markdown>
                <span className="shrink-0 text-xs font-medium text-muted-foreground">
                  {isCorrect && isYours && 'Your answer · correct'}
                  {isCorrect && !isYours && 'Correct answer'}
                  {!isCorrect && isYours && 'Your answer'}
                </span>
              </li>
            )
          })}
          {result.your_answer === null && <li className="text-[13px] text-muted-foreground">You left this blank.</li>}
        </ul>
      ) : (
        <dl className="mt-3.5 grid gap-3 sm:grid-cols-2">
          <div className="rounded-lg border border-border px-3 py-2.5">
            <dt className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Your answer</dt>
            <dd className="mt-1 whitespace-pre-wrap break-words text-sm text-foreground">
              {yours ?? <span className="text-muted-foreground">No answer</span>}
            </dd>
          </div>
          <div className="rounded-lg border border-success/40 bg-success-soft px-3 py-2.5">
            <dt className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              {selfGraded ? 'Model answer' : 'Correct answer'}
            </dt>
            <dd className="mt-1 text-sm text-foreground">
              {selfGraded ? <Markdown compact>{correct ?? ''}</Markdown> : correct}
              {type === 'computational' && (
                <span className="mt-0.5 block text-xs text-muted-foreground">
                  Answers within {toleranceLabel(result.tolerance)} are accepted.
                </span>
              )}
            </dd>
          </div>
        </dl>
      )}

      {result.rubric && (
        <div className="mt-3">
          <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">A full answer includes</p>
          <Markdown compact className="mt-1">
            {result.rubric}
          </Markdown>
        </div>
      )}

      {selfGraded && result.your_answer !== null && (
        <div className="mt-3.5 flex flex-wrap items-center gap-2 rounded-lg bg-muted/60 px-3 py-2.5">
          <p className="mr-1 text-sm font-medium text-foreground">
            {result.correct === null ? 'Compare with the model answer. How did you do?' : 'Your own mark:'}
          </p>
          <button
            type="button"
            aria-pressed={result.correct === true}
            disabled={saving}
            onClick={() => onMark(true)}
            className={cn(
              buttonClasses('secondary', 'sm'),
              result.correct === true && 'border-success/50 bg-success-soft text-success hover:bg-success-soft',
            )}
          >
            <Check className="h-3.5 w-3.5" aria-hidden="true" />I got it right
          </button>
          <button
            type="button"
            aria-pressed={result.correct === false}
            disabled={saving}
            onClick={() => onMark(false)}
            className={cn(
              buttonClasses('secondary', 'sm'),
              result.correct === false && 'border-danger/50 bg-danger-soft text-danger hover:bg-danger-soft',
            )}
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />I got it wrong
          </button>
        </div>
      )}

      {result.explanation && (
        <div className="mt-3.5 border-t border-border pt-3">
          <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Explanation</p>
          <Markdown compact className="mt-1">
            {result.explanation}
          </Markdown>
        </div>
      )}

      <SlideChips lectureId={lectureId} slideNumbers={result.slide_numbers} label="Review" className="mt-3" />
    </Card>
  )
}

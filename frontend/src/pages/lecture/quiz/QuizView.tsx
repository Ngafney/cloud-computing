import { ArrowLeft, Clock, SearchX, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { errorMessage, isNotFound } from '@/api/errors'
import { useQuiz } from '@/api/studyQueries'
import type { Lecture } from '@/api/types'
import { LectureStatusDetail } from '@/components/lecture/LectureStatus'
import { Button } from '@/components/ui/button'
import { Callout, Card, EmptyState, Progress, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { quizTitle, typesLabel } from '@/lib/quiz'
import { QuizResults } from './QuizResults'
import { QuizRunner } from './QuizRunner'

type QuizViewProps = {
  lecture: Lecture
  quizId: string
  /** Back to the list of quizzes. */
  onClose: () => void
}

/** One quiz: waiting for it to be written, taking it, or looking at the results. */
export function QuizView({ lecture, quizId, onClose }: QuizViewProps) {
  const query = useQuiz(lecture.lecture_id, quizId)
  const [retaking, setRetaking] = useState(false)
  const quiz = query.data

  const back = (
    <Button variant="ghost" size="sm" onClick={onClose} className="-ml-2">
      <ArrowLeft className="h-4 w-4" aria-hidden="true" />
      All quizzes
    </Button>
  )

  if (query.isLoading) {
    return (
      <div aria-busy="true" aria-label="Loading quiz">
        {back}
        <Skeleton className="mt-4 h-6 w-64 max-w-full" />
        <Skeleton className="mt-5 h-40 w-full" />
        <SkeletonText lines={3} className="mt-5" />
      </div>
    )
  }

  if (query.isError || !quiz) {
    if (isNotFound(query.error)) {
      return (
        <EmptyState
          icon={SearchX}
          title="Quiz not found"
          description="It may belong to another lecture, or it was deleted together with its lecture."
          action={
            <Button variant="secondary" onClick={onClose}>
              Back to quizzes
            </Button>
          }
        />
      )
    }
    return (
      <>
        {back}
        <Callout
          tone="danger"
          className="mt-4"
          title="We couldn’t load this quiz"
          action={
            <Button variant="secondary" size="sm" onClick={() => query.refetch()}>
              Try again
            </Button>
          }
        >
          {errorMessage(query.error)}
        </Callout>
      </>
    )
  }

  const heading = (
    <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <h2 className="text-lg font-semibold tracking-tight text-foreground">{quizTitle(quiz)}</h2>
      <p className="text-[13px] text-muted-foreground">{typesLabel(quiz.types)}</p>
    </div>
  )

  if (quiz.status === 'queued') {
    return (
      <div>
        {back}
        <Card className="mx-auto mt-4 max-w-lg p-6 text-center" role="status">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-accent-soft text-accent">
            <Clock className="h-5 w-5" aria-hidden="true" />
          </div>
          <p className="mt-4 text-[15px] font-semibold text-foreground">This quiz is in line</p>
          <p className="mt-1 text-sm text-muted-foreground">
            {quizTitle(quiz)} from {lecture.title}. It will be written automatically as soon as the lecture has
            finished processing, and this page updates by itself.
          </p>
          <LectureStatusDetail lecture={lecture} className="mx-auto mt-5 max-w-xs text-left" />
        </Card>
      </div>
    )
  }

  if (quiz.status === 'generating') {
    return (
      <div>
        {back}
        <Card className="mx-auto mt-4 max-w-lg p-6 text-center" role="status">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-accent-soft text-accent">
            <Sparkles className="h-5 w-5" aria-hidden="true" />
          </div>
          <p className="mt-4 text-[15px] font-semibold text-foreground">Writing your quiz</p>
          <p className="mt-1 text-sm text-muted-foreground">
            {quizTitle(quiz)} from {lecture.title}. Numeric answers are double-checked by calculation. This
            usually takes under a minute, and the page updates by itself.
          </p>
          <Progress label="Writing the quiz" className="mx-auto mt-5 max-w-xs" />
        </Card>
      </div>
    )
  }

  if (quiz.status === 'failed') {
    return (
      <div>
        {back}
        <Callout
          tone="danger"
          className="mt-4"
          title="This quiz couldn’t be generated"
          action={
            <Button variant="secondary" size="sm" onClick={onClose}>
              Back to quizzes
            </Button>
          }
        >
          {quiz.error_message || 'Something went wrong while writing it.'} You can start a new one.
        </Callout>
      </div>
    )
  }

  const showResults = quiz.result !== null && !retaking

  return (
    <div>
      {back}
      {heading}
      <div className="mt-5">
        {showResults && quiz.result ? (
          <QuizResults
            lecture={lecture}
            quiz={quiz}
            result={quiz.result}
            onRetake={() => setRetaking(true)}
            onClose={onClose}
          />
        ) : (
          <QuizRunner
            lecture={lecture}
            quiz={quiz}
            isRetake={retaking}
            onSubmitted={() => setRetaking(false)}
            onCancelRetake={retaking ? () => setRetaking(false) : undefined}
          />
        )}
      </div>
    </div>
  )
}

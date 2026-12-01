import { Clock, Layers, Sparkles } from 'lucide-react'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useFlashcards, useGenerateFlashcards } from '@/api/studyQueries'
import type { Lecture } from '@/api/types'
import { LectureStatusDetail } from '@/components/lecture/LectureStatus'
import { Button, buttonClasses } from '@/components/ui/button'
import { Callout, Card, EmptyState, Progress, Skeleton } from '@/components/ui/primitives'
import { lecturePath } from '@/lib/routes'
import { FlashcardDeck } from './flashcards/FlashcardDeck'

/**
 * Lecture tab: flashcards (SPEC 2.5). Loaded on demand: it renders Markdown and maths.
 *
 * The cards can be asked for before the lecture has finished processing. They
 * are then "queued" and written automatically the moment the lecture is ready.
 */
export default function FlashcardsTab({ lecture }: { lecture: Lecture }) {
  const flashcards = useFlashcards(lecture.lecture_id)
  const generate = useGenerateFlashcards(lecture.lecture_id)
  const data = flashcards.data
  const lectureReady = lecture.status === 'completed'

  if (flashcards.isLoading) {
    return (
      <div aria-busy="true" aria-label="Loading flashcards" className="mx-auto max-w-3xl">
        <Skeleton className="h-4 w-48" />
        <Skeleton className="mt-5 h-72 w-full rounded-2xl" />
        <Skeleton className="mx-auto mt-4 h-9 w-72 max-w-full" />
      </div>
    )
  }

  if (flashcards.isError || !data) {
    return (
      <Callout
        tone="danger"
        title="We couldn’t load the flashcards"
        action={
          <Button variant="secondary" size="sm" onClick={() => flashcards.refetch()}>
            Try again
          </Button>
        }
      >
        {errorMessage(flashcards.error)}
      </Callout>
    )
  }

  const startError = generate.isError ? (
    <Callout tone="danger" title="That didn’t start" className="mx-auto mt-4 max-w-lg text-left">
      {errorMessage(generate.error)}
    </Callout>
  ) : null

  if (data.status === 'queued') {
    return (
      <Card className="mx-auto max-w-lg p-6 text-center" role="status">
        <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-accent-soft text-accent">
          <Clock className="h-5 w-5" aria-hidden="true" />
        </div>
        <p className="mt-4 text-[15px] font-semibold text-foreground">Your flashcards are in line</p>
        <p className="mt-1 text-sm text-muted-foreground">
          They will be written automatically as soon as this lecture has finished processing. There is nothing
          you need to do, and this page updates by itself.
        </p>
        <LectureStatusDetail lecture={lecture} className="mx-auto mt-5 max-w-xs text-left" />
        <Link to={lecturePath(lecture.lecture_id)} className={buttonClasses('secondary', 'sm', 'mt-5')}>
          Read the slides in the meantime
        </Link>
      </Card>
    )
  }

  if (data.status === 'generating') {
    return (
      <Card className="mx-auto max-w-lg p-6 text-center" role="status">
        <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-accent-soft text-accent">
          <Sparkles className="h-5 w-5" aria-hidden="true" />
        </div>
        <p className="mt-4 text-[15px] font-semibold text-foreground">Writing your flashcards</p>
        <p className="mt-1 text-sm text-muted-foreground">
          The cards are made from this lecture’s slide explanations and study guide. It usually takes under a
          minute, and this page updates by itself.
        </p>
        <Progress label="Writing flashcards" className="mx-auto mt-5 max-w-xs" />
      </Card>
    )
  }

  if (data.status === 'failed') {
    return (
      <>
        <Callout
          tone="danger"
          title="The flashcards couldn’t be generated"
          className="mx-auto max-w-lg"
          action={
            <Button variant="secondary" size="sm" loading={generate.isPending} onClick={() => generate.mutate()}>
              Try again
            </Button>
          }
        >
          {data.error_message || 'Something went wrong while writing them.'}
        </Callout>
        {startError}
      </>
    )
  }

  if (data.status === 'not_generated' || data.cards.length === 0) {
    return (
      <>
        <EmptyState
          icon={Layers}
          title={lectureReady ? 'No flashcards for this lecture yet' : 'Flashcards for this lecture'}
          description={
            lectureReady
              ? 'Make a deck of about 15 to 30 cards from this lecture. They test understanding as well as definitions, and every card links back to its slide.'
              : 'This lecture isn’t ready yet. You can ask for its flashcards now: writing them will start automatically when the lecture finishes processing.'
          }
          action={
            <Button loading={generate.isPending} onClick={() => generate.mutate()}>
              {!generate.isPending && <Sparkles className="h-4 w-4" aria-hidden="true" />}
              Generate flashcards
            </Button>
          }
        />
        {startError}
      </>
    )
  }

  return <FlashcardDeck lecture={lecture} data={data} />
}

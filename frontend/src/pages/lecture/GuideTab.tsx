import { FileText } from 'lucide-react'
import { errorMessage } from '@/api/errors'
import { useStudyGuide } from '@/api/queries'
import type { Lecture } from '@/api/types'
import { Markdown } from '@/components/Markdown'
import { Button } from '@/components/ui/button'
import { Callout, EmptyState, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { formatDateTime } from '@/lib/format'

/** Lecture tab: the study guide of a finished lecture. Loaded on demand: it renders Markdown and maths. */
export default function GuideTab({ lecture }: { lecture: Lecture }) {
  const guide = useStudyGuide(lecture.lecture_id)

  if (guide.isLoading) {
    return (
      <div aria-busy="true" aria-label="Loading study guide" className="mx-auto max-w-3xl">
        <Skeleton className="h-7 w-2/3" />
        <SkeletonText lines={5} className="mt-5" />
        <SkeletonText lines={4} className="mt-6" />
      </div>
    )
  }

  if (guide.isError) {
    return (
      <Callout
        tone="danger"
        title="We couldn’t load the study guide"
        className="mx-auto max-w-3xl"
        action={
          <Button variant="secondary" size="sm" onClick={() => guide.refetch()}>
            Try again
          </Button>
        }
      >
        {errorMessage(guide.error)}
      </Callout>
    )
  }

  if (!guide.data) {
    return (
      <EmptyState
        icon={FileText}
        title="The study guide isn’t available yet"
        description="The lecture is marked as ready, but its study guide hasn’t been saved. Try again in a moment."
        action={
          <Button variant="secondary" onClick={() => guide.refetch()}>
            Check again
          </Button>
        }
      />
    )
  }

  return (
    <article aria-label={`Study guide for ${lecture.title}`} className="mx-auto max-w-3xl">
      <Markdown>{guide.data.markdown}</Markdown>
      <p className="mt-10 border-t border-border pt-4 text-xs text-subtle-foreground">
        Generated {formatDateTime(guide.data.generated_at)}
        {guide.data.model_id ? ` · ${guide.data.model_id}` : ''}. Written by AI: check anything important against
        your slides.
      </p>
    </article>
  )
}

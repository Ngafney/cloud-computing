import { BookOpenText, FileText, Layers, ListChecks, MessagesSquare, UploadCloud, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useCourseLectures } from '@/api/queries'
import type { Course } from '@/api/types'
import { LectureRow } from '@/components/lecture/LectureRow'
import { Button, buttonClasses } from '@/components/ui/button'
import { Badge, Callout, Card, EmptyState, SectionTitle, Skeleton } from '@/components/ui/primitives'
import { formatDate } from '@/lib/format'
import { isActiveStatus, sortByRecent } from '@/lib/lecture'

const RECENT_COUNT = 3

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <Card className="px-4 py-3">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-xl font-semibold tabular-nums text-foreground">{value}</dd>
    </Card>
  )
}

function SectionLink({
  to,
  icon: Icon,
  title,
  text,
  soon = false,
}: {
  to: string
  icon: LucideIcon
  title: string
  text: string
  soon?: boolean
}) {
  return (
    <li>
      <Link
        to={to}
        className="flex h-full items-start gap-3 rounded-xl border border-border bg-surface p-4 transition-colors hover:border-border-strong"
      >
        <Icon className="mt-0.5 h-[18px] w-[18px] shrink-0 text-muted-foreground" aria-hidden="true" />
        <span className="min-w-0">
          <span className="flex flex-wrap items-center gap-2 text-sm font-semibold text-foreground">
            {title}
            {soon && <Badge>Coming soon</Badge>}
          </span>
          <span className="mt-0.5 block text-[13px] text-muted-foreground">{text}</span>
        </span>
      </Link>
    </li>
  )
}

export function OverviewTab({ course }: { course: Course }) {
  const lectures = useCourseLectures(course.course_id)
  const base = `/courses/${course.course_id}`
  const list = lectures.data ?? []
  const ready = list.filter((l) => l.status === 'completed').length
  const working = list.filter((l) => isActiveStatus(l.status)).length

  return (
    <div className="space-y-8">
      {lectures.isError && (
        <Callout
          tone="danger"
          title="We couldn’t load this course’s lectures"
          action={
            <Button variant="secondary" size="sm" onClick={() => lectures.refetch()}>
              Try again
            </Button>
          }
        >
          {errorMessage(lectures.error)}
        </Callout>
      )}

      {lectures.isLoading && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-busy="true" aria-label="Loading overview">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-[68px] rounded-xl" />
          ))}
        </div>
      )}

      {lectures.isSuccess && list.length === 0 && (
        <EmptyState
          icon={UploadCloud}
          title="Upload your first lecture"
          description="Add a lecture PDF to this course. Each slide gets a tutor-style explanation, and the whole lecture gets a study guide."
          action={
            <Link to={`${base}/lectures`} className={buttonClasses('primary', 'md')}>
              <UploadCloud className="h-4 w-4" aria-hidden="true" />
              Upload a lecture
            </Link>
          }
        />
      )}

      {lectures.isSuccess && list.length > 0 && (
        <>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label="Lectures" value={list.length} />
            <Stat label="Ready to study" value={ready} />
            <Stat label="Being processed" value={working} />
            <Stat label="Course created" value={formatDate(course.created_at)} />
          </dl>

          <section aria-labelledby="overview-recent">
            <div className="mb-3 flex items-center justify-between">
              <SectionTitle>
                <span id="overview-recent">Recently updated</span>
              </SectionTitle>
              <Link to={`${base}/lectures`} className="rounded text-[13px] font-medium text-accent hover:underline">
                All lectures
              </Link>
            </div>
            <Card>
              <ul className="divide-y divide-border">
                {sortByRecent(list)
                  .slice(0, RECENT_COUNT)
                  .map((lecture) => (
                    <LectureRow key={lecture.lecture_id} lecture={lecture} />
                  ))}
              </ul>
            </Card>
          </section>
        </>
      )}

      <section aria-labelledby="overview-sections">
        <SectionTitle className="mb-3">
          <span id="overview-sections">In this course</span>
        </SectionTitle>
        <ul className="grid gap-3 sm:grid-cols-2">
          <SectionLink
            to={`${base}/lectures`}
            icon={FileText}
            title="Lectures"
            text="Upload slides and open them side by side with explanations."
          />
          <SectionLink
            to={`${base}/study-guide`}
            icon={BookOpenText}
            title="Study Guide"
            text="A structured guide for each lecture: concepts, formulas, examples."
          />
          <SectionLink to={`${base}/flashcards`} icon={Layers} title="Flashcards" text="Quick review cards." soon />
          <SectionLink to={`${base}/quiz`} icon={ListChecks} title="Practice Quiz" text="Test yourself." soon />
          <SectionLink
            to={`${base}/tutor`}
            icon={MessagesSquare}
            title="AI Tutor"
            text="Ask questions about your slides."
            soon
          />
        </ul>
      </section>
    </div>
  )
}

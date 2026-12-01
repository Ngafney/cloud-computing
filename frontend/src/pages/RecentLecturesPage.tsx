import { Clock, Plus, UploadCloud } from 'lucide-react'
import { Link } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useAllLectures, useCourses } from '@/api/queries'
import { LectureRow } from '@/components/lecture/LectureRow'
import { Button, buttonClasses } from '@/components/ui/button'
import { Callout, Card, EmptyState, PageContainer, PageHeader, Skeleton } from '@/components/ui/primitives'
import { useDocumentTitle } from '@/lib/hooks'

export default function RecentLecturesPage() {
  useDocumentTitle('Recent Lectures')
  const courses = useCourses()
  const { lectures, isLoading, error, refetch } = useAllLectures()
  const firstCourse = courses.data?.[0]

  return (
    <PageContainer>
      <PageHeader title="Recent Lectures" description="Every lecture from all of your courses, newest first." />

      {error && (
        <Callout
          tone="danger"
          title="We couldn’t load your lectures"
          action={
            <Button variant="secondary" size="sm" onClick={refetch}>
              Try again
            </Button>
          }
        >
          {errorMessage(error)}
        </Callout>
      )}

      {isLoading && !error && (
        <Card className="divide-y divide-border" aria-busy="true" aria-label="Loading lectures">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex items-center gap-4 px-4 py-4">
              <Skeleton className="h-9 w-9 rounded-lg" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-4 w-1/2" />
                <Skeleton className="h-3 w-1/3" />
              </div>
            </div>
          ))}
        </Card>
      )}

      {!isLoading && !error && lectures.length === 0 && (
        <EmptyState
          icon={Clock}
          title="No lectures yet"
          description={
            firstCourse
              ? 'Upload a lecture PDF to one of your courses and it will show up here.'
              : 'Create a course first, then upload a lecture PDF to it.'
          }
          action={
            firstCourse ? (
              <Link to={`/courses/${firstCourse.course_id}/lectures`} className={buttonClasses('primary', 'md')}>
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                Upload a lecture
              </Link>
            ) : (
              <Link to="/courses?new=1" className={buttonClasses('primary', 'md')}>
                <Plus className="h-4 w-4" aria-hidden="true" />
                Create a course
              </Link>
            )
          }
        />
      )}

      {!isLoading && lectures.length > 0 && (
        <Card>
          <ul className="divide-y divide-border">
            {lectures.map((lecture) => (
              <LectureRow key={lecture.lecture_id} lecture={lecture} showCourse />
            ))}
          </ul>
        </Card>
      )}
    </PageContainer>
  )
}

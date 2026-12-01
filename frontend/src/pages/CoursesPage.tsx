import { Library, Plus } from 'lucide-react'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useCourses } from '@/api/queries'
import type { Course } from '@/api/types'
import { CourseCard } from '@/components/course/CourseCard'
import { CourseFormDialog } from '@/components/course/CourseFormDialog'
import { DeleteCourseDialog } from '@/components/course/DeleteCourseDialog'
import { Button } from '@/components/ui/button'
import { Callout, Card, EmptyState, PageContainer, PageHeader, Skeleton } from '@/components/ui/primitives'
import { useDocumentTitle } from '@/lib/hooks'
import { coursePath } from '@/lib/routes'

export default function CoursesPage() {
  useDocumentTitle('Courses')
  const navigate = useNavigate()
  const courses = useCourses()
  const [searchParams, setSearchParams] = useSearchParams()
  const [editing, setEditing] = useState<Course | null>(null)
  const [deleting, setDeleting] = useState<Course | null>(null)

  // "/courses?new=1" opens the create window (used by "New course" in the sidebar).
  const createOpen = searchParams.get('new') === '1'
  const setCreateOpen = (open: boolean) => setSearchParams(open ? { new: '1' } : {}, { replace: true })

  return (
    <PageContainer>
      <PageHeader
        title="Courses"
        description="Each course holds the lectures for one class."
        actions={
          // With no courses yet, the empty state below carries the one button.
          !(courses.isSuccess && courses.data.length === 0) && (
            <Button onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              New course
            </Button>
          )
        }
      />

      {courses.isError && (
        <Callout
          tone="danger"
          title="We couldn’t load your courses"
          action={
            <Button variant="secondary" size="sm" onClick={() => courses.refetch()}>
              Try again
            </Button>
          }
        >
          {errorMessage(courses.error)}
        </Callout>
      )}

      {courses.isLoading && (
        <div className="grid gap-3 sm:grid-cols-2" aria-busy="true" aria-label="Loading courses">
          {[0, 1, 2, 3].map((i) => (
            <Card key={i} className="space-y-3 p-4">
              <div className="flex gap-3">
                <Skeleton className="h-9 w-9 rounded-lg" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-4 w-2/3" />
                  <Skeleton className="h-3 w-full" />
                </div>
              </div>
              <Skeleton className="h-3 w-1/3" />
            </Card>
          ))}
        </div>
      )}

      {courses.isSuccess && courses.data.length === 0 && (
        <EmptyState
          icon={Library}
          title="No courses yet"
          description="Create a course for a class you’re taking. Then you can upload its lecture slides."
          action={
            <Button onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" aria-hidden="true" />
              Create your first course
            </Button>
          }
        />
      )}

      {courses.isSuccess && courses.data.length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2">
          {courses.data.map((course) => (
            <CourseCard key={course.course_id} course={course} onEdit={setEditing} onDelete={setDeleting} />
          ))}
        </div>
      )}

      <CourseFormDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onSaved={(course) => navigate(coursePath(course.course_id))}
      />
      <CourseFormDialog open={editing !== null} onClose={() => setEditing(null)} course={editing ?? undefined} />
      <DeleteCourseDialog course={deleting} onClose={() => setDeleting(null)} />
    </PageContainer>
  )
}

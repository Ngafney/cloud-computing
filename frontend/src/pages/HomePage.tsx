import { ArrowRight, FolderPlus, Plus, Sparkles, UploadCloud } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { errorMessage } from '@/api/errors'
import { useAllLectures, useCourses } from '@/api/queries'
import type { Course } from '@/api/types'
import { CourseCard } from '@/components/course/CourseCard'
import { CourseFormDialog } from '@/components/course/CourseFormDialog'
import { LectureRow } from '@/components/lecture/LectureRow'
import { Button, buttonClasses } from '@/components/ui/button'
import { Callout, Card, PageContainer, PageHeader, SectionTitle, Skeleton } from '@/components/ui/primitives'
import { greeting } from '@/lib/format'
import { useDocumentTitle } from '@/lib/hooks'
import { canOpenViewer } from '@/lib/lecture'
import { coursePath } from '@/lib/routes'

const RECENT_COUNT = 5
const COURSE_COUNT = 6

const STEPS = [
  {
    icon: FolderPlus,
    title: 'Create a course',
    text: 'One for each class you are taking. It keeps that class’s lectures together.',
  },
  {
    icon: UploadCloud,
    title: 'Upload a lecture PDF',
    text: 'Drop in your slides. You can watch them being processed, slide by slide.',
  },
  {
    icon: Sparkles,
    title: 'Open the lecture and study',
    text: 'Every slide explained, plus a study guide, flashcards, quizzes and a tutor, all in one place.',
  },
]

function RowsSkeleton({ rows }: { rows: number }) {
  return (
    <Card className="divide-y divide-border">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-4">
          <Skeleton className="h-9 w-9 rounded-lg" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="h-3 w-1/3" />
          </div>
        </div>
      ))}
    </Card>
  )
}

/** The first page after signing in: the lectures you were last working on, then your courses. */
export default function HomePage() {
  useDocumentTitle('Home')
  const navigate = useNavigate()
  const courses = useCourses()
  const all = useAllLectures()
  const [createOpen, setCreateOpen] = useState(false)

  const openNewCourse = (course: Course) => navigate(coursePath(course.course_id))
  const courseList = courses.data ?? []
  const firstRun = courses.isSuccess && courseList.length === 0
  const lecturesLoaded = !all.isLoading && !all.error
  // Only lectures there is something to open: a failed upload is dealt with in its course.
  const recent = all.lectures.filter(canOpenViewer).slice(0, RECENT_COUNT)
  const noLecturesYet = courseList.length > 0 && lecturesLoaded && recent.length === 0

  return (
    <PageContainer>
      <PageHeader
        title={greeting()}
        description={firstRun ? undefined : 'Pick up where you left off, or open a course.'}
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
        <div aria-busy="true" aria-label="Loading your lectures and courses">
          <RowsSkeleton rows={3} />
        </div>
      )}

      {firstRun && (
        <Card className="p-6 sm:p-10">
          <h2 className="text-xl font-semibold tracking-tight text-foreground">Welcome to StudyPartner AI</h2>
          <p className="mt-1.5 max-w-xl text-sm text-muted-foreground">
            Turn your lecture slides into something you can study from. It takes three steps.
          </p>
          <ol className="mt-7 grid gap-5 sm:grid-cols-3">
            {STEPS.map(({ icon: Icon, title, text }, index) => (
              <li key={title} className="flex gap-3 sm:flex-col sm:gap-0">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
                  <Icon className="h-[18px] w-[18px]" aria-hidden="true" />
                </div>
                <div className="sm:mt-3">
                  <p className="text-sm font-semibold text-foreground">
                    <span className="text-muted-foreground">{index + 1}.</span> {title}
                  </p>
                  <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{text}</p>
                </div>
              </li>
            ))}
          </ol>
          <Button className="mt-8" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" aria-hidden="true" />
            Create your first course
          </Button>
        </Card>
      )}

      {courses.isSuccess && courseList.length > 0 && (
        <div className="space-y-10">
          <section aria-labelledby="recent-heading">
            <SectionTitle className="mb-3">
              <span id="recent-heading">Continue where you left off</span>
            </SectionTitle>

            {all.isLoading && (
              <div aria-busy="true" aria-label="Loading your lectures">
                <RowsSkeleton rows={2} />
              </div>
            )}

            {!all.isLoading && all.error && (
              <Callout
                tone="danger"
                title="We couldn’t load your lectures"
                action={
                  <Button variant="secondary" size="sm" onClick={all.refetch}>
                    Try again
                  </Button>
                }
              >
                {errorMessage(all.error)}
              </Callout>
            )}

            {noLecturesYet && (
              <Card className="flex flex-col items-start gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-[15px] font-semibold text-foreground">Next step: upload a lecture</p>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Add a lecture PDF to <span className="font-medium text-foreground">{courseList[0]!.name}</span>{' '}
                    and watch it turn into explanations and a study guide. It will show up here.
                  </p>
                </div>
                <Link to={coursePath(courseList[0]!.course_id)} className={buttonClasses('primary', 'md')}>
                  <UploadCloud className="h-4 w-4" aria-hidden="true" />
                  Upload a lecture
                </Link>
              </Card>
            )}

            {lecturesLoaded && recent.length > 0 && (
              <Card>
                <ul className="divide-y divide-border">
                  {recent.map((lecture) => (
                    <LectureRow key={lecture.lecture_id} lecture={lecture} showCourse />
                  ))}
                </ul>
              </Card>
            )}
          </section>

          <section aria-labelledby="courses-heading">
            <div className="mb-3 flex items-center justify-between gap-3">
              <SectionTitle>
                <span id="courses-heading">Your courses</span>
              </SectionTitle>
              <Button variant="secondary" size="sm" onClick={() => setCreateOpen(true)}>
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                New course
              </Button>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {courseList.slice(0, COURSE_COUNT).map((course) => (
                <CourseCard key={course.course_id} course={course} />
              ))}
            </div>
            {courseList.length > COURSE_COUNT && (
              <Link
                to="/courses"
                className="mt-3 inline-flex items-center gap-1 rounded text-[13px] font-medium text-accent hover:underline"
              >
                All {courseList.length} courses
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            )}
          </section>
        </div>
      )}

      <CourseFormDialog open={createOpen} onClose={() => setCreateOpen(false)} onSaved={openNewCourse} />
    </PageContainer>
  )
}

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
import {
  Callout,
  Card,
  PageContainer,
  PageHeader,
  SectionTitle,
  Skeleton,
} from '@/components/ui/primitives'
import { useDocumentTitle } from '@/lib/hooks'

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
    title: 'Explore and study',
    text: 'Read a tutor-style explanation next to every slide, then open the study guide.',
  },
]

export default function HomePage() {
  useDocumentTitle('Home')
  const navigate = useNavigate()
  const courses = useCourses()
  const all = useAllLectures()
  const [createOpen, setCreateOpen] = useState(false)

  const openNewCourse = (course: Course) => navigate(`/courses/${course.course_id}/lectures`)
  const courseList = courses.data ?? []
  const firstRun = courses.isSuccess && courseList.length === 0
  const noLecturesYet = courses.isSuccess && courseList.length > 0 && !all.isLoading && all.lectures.length === 0

  return (
    <PageContainer>
      <PageHeader
        title="Home"
        description="Your recent lectures and courses."
        actions={
          !firstRun && (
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
        <div className="space-y-8" aria-busy="true" aria-label="Loading your dashboard">
          <Card className="divide-y divide-border">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex items-center gap-4 px-4 py-4">
                <Skeleton className="h-9 w-9 rounded-lg" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-4 w-1/2" />
                  <Skeleton className="h-3 w-1/3" />
                </div>
              </div>
            ))}
          </Card>
        </div>
      )}

      {firstRun && (
        <Card className="p-6 sm:p-10">
          <h2 className="text-xl font-semibold tracking-tight text-foreground">Welcome to StudyPartner AI</h2>
          <p className="mt-1.5 max-w-xl text-sm text-muted-foreground">
            Upload your lecture slides and get a clear explanation of every slide plus a full study guide.
            It takes three steps.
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
            <div className="mb-3 flex items-center justify-between">
              <SectionTitle>
                <span id="recent-heading">Recent lectures</span>
              </SectionTitle>
              {all.lectures.length > RECENT_COUNT && (
                <Link to="/recent" className="rounded text-[13px] font-medium text-accent hover:underline">
                  View all
                </Link>
              )}
            </div>

            {all.isLoading && (
              <Card className="divide-y divide-border" aria-busy="true">
                {[0, 1].map((i) => (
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

            {noLecturesYet && (
              <Card className="flex flex-col items-start gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-[15px] font-semibold text-foreground">Next step: upload your first lecture</p>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Add a lecture PDF to <span className="font-medium text-foreground">{courseList[0]!.name}</span>{' '}
                    and watch it turn into explanations and a study guide.
                  </p>
                </div>
                <Link to={`/courses/${courseList[0]!.course_id}/lectures`} className={buttonClasses('primary', 'md')}>
                  <UploadCloud className="h-4 w-4" aria-hidden="true" />
                  Upload a lecture
                </Link>
              </Card>
            )}

            {!all.isLoading && all.lectures.length > 0 && (
              <Card>
                <ul className="divide-y divide-border">
                  {all.lectures.slice(0, RECENT_COUNT).map((lecture) => (
                    <LectureRow key={lecture.lecture_id} lecture={lecture} showCourse />
                  ))}
                </ul>
              </Card>
            )}
          </section>

          <section aria-labelledby="courses-heading">
            <div className="mb-3 flex items-center justify-between">
              <SectionTitle>
                <span id="courses-heading">Your courses</span>
              </SectionTitle>
              <Link
                to="/courses"
                className="inline-flex items-center gap-1 rounded text-[13px] font-medium text-accent hover:underline"
              >
                All courses
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {courseList.slice(0, COURSE_COUNT).map((course) => (
                <CourseCard key={course.course_id} course={course} />
              ))}
            </div>
          </section>
        </div>
      )}

      <CourseFormDialog open={createOpen} onClose={() => setCreateOpen(false)} onSaved={openNewCourse} />
    </PageContainer>
  )
}

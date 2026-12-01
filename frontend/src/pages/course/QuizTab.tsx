import { ListChecks } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import type { Course, Lecture } from '@/api/types'
import { LectureGate } from '@/components/study/LectureGate'
import { QuizHome } from './quiz/QuizHome'
import { QuizView } from './quiz/QuizView'

/** Course tab: practice quizzes for one lecture (SPEC 2.6). Loaded on demand: it renders Markdown and maths. */
export default function QuizTab({ course }: { course: Course }) {
  return (
    <LectureGate course={course} noun="practice quizzes" icon={ListChecks}>
      {(lecture) => <LectureQuizzes lecture={lecture} />}
    </LectureGate>
  )
}

/** Either the list of quizzes with the "new quiz" form, or one open quiz (`?quiz=<id>`). */
function LectureQuizzes({ lecture }: { lecture: Lecture }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const quizId = searchParams.get('quiz')

  // A new history entry each time, so the browser's Back button returns to the list.
  const open = (id: string | null) => {
    setSearchParams(id ? { lecture: lecture.lecture_id, quiz: id } : { lecture: lecture.lecture_id })
  }

  if (quizId) return <QuizView key={quizId} lecture={lecture} quizId={quizId} onClose={() => open(null)} />
  return <QuizHome lecture={lecture} onOpen={open} />
}

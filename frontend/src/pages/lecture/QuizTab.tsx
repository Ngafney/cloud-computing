import { useSearchParams } from 'react-router-dom'
import type { Lecture } from '@/api/types'
import { QuizHome } from './quiz/QuizHome'
import { QuizView } from './quiz/QuizView'

/**
 * Lecture tab: practice quizzes for a finished lecture (SPEC 2.6). Either the
 * list of quizzes with the "new quiz" form, or one open quiz (`?quiz=<id>`).
 * Loaded on demand: it renders Markdown and maths.
 */
export default function QuizTab({ lecture }: { lecture: Lecture }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const quizId = searchParams.get('quiz')

  // A new history entry each time, so the browser's Back button returns to the list.
  const open = (id: string | null) => setSearchParams(id ? { quiz: id } : {})

  if (quizId) return <QuizView key={quizId} lecture={lecture} quizId={quizId} onClose={() => open(null)} />
  return <QuizHome lecture={lecture} onOpen={open} />
}

import type { Lecture } from '@/api/types'
import TutorChat from '@/components/tutor/TutorChat'

/** Lecture tab: the tutor, answering from this lecture's slides only. Loaded on demand: it renders Markdown and maths. */
export default function TutorTab({ lecture }: { lecture: Lecture }) {
  return <TutorChat scope={{ type: 'lecture', lecture_id: lecture.lecture_id }} lecture={lecture} />
}

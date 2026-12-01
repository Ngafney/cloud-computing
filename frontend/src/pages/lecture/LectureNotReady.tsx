import { BookOpenText, Layers, ListChecks, MessagesSquare, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { Lecture } from '@/api/types'
import { LectureStatusDetail } from '@/components/lecture/LectureStatus'
import { buttonClasses } from '@/components/ui/button'
import { Callout, Card } from '@/components/ui/primitives'
import { isActiveStatus } from '@/lib/lecture'
import { coursePath, lecturePath, type LectureTab } from '@/lib/routes'

type StudyTab = Exclude<LectureTab, 'slides'>

const COPY: Record<StudyTab, { icon: LucideIcon; title: string; text: string }> = {
  guide: {
    icon: BookOpenText,
    title: 'The study guide is on its way',
    text: 'It is written once every slide has been explained.',
  },
  flashcards: {
    icon: Layers,
    title: 'Flashcards are available when processing finishes',
    text: 'They are made from the slide explanations and the study guide.',
  },
  quiz: {
    icon: ListChecks,
    title: 'Quizzes are available when processing finishes',
    text: 'Questions are written from the finished lecture.',
  },
  tutor: {
    icon: MessagesSquare,
    title: 'The tutor is available when processing finishes',
    text: 'It answers from your slides, so it needs the finished lecture.',
  },
}

/**
 * Shown on the Study guide and Ask tutor tabs until the lecture is ready: what
 * is happening, how far along it is, and what can be done in the meantime.
 * (Flashcards and quizzes can be asked for early, so those tabs show their own
 * controls while the lecture waits or is processed. They land here only when
 * the lecture failed or its upload never arrived.) The tab itself stays where it is.
 */
export function LectureNotReady({ lecture, tab }: { lecture: Lecture; tab: StudyTab }) {
  const course = (
    <Link to={coursePath(lecture.course_id)} className={buttonClasses('secondary', 'sm')}>
      Back to the course
    </Link>
  )

  if (lecture.status === 'failed') {
    return (
      <Callout tone="danger" title="This lecture couldn’t be processed" action={course} className="mx-auto max-w-xl">
        {lecture.error_message || 'Something went wrong while processing it.'} Delete it in the course and upload
        the PDF again.
      </Callout>
    )
  }

  if (!isActiveStatus(lecture.status)) {
    // "awaiting_upload": the file never arrived.
    return (
      <Callout tone="warning" title="The upload for this lecture didn’t finish" action={course} className="mx-auto max-w-xl">
        Delete it in the course and upload the PDF again.
      </Callout>
    )
  }

  const { icon: Icon, title, text } = COPY[tab]
  return (
    <Card className="mx-auto max-w-xl px-6 py-8 text-center sm:px-10" role="status">
      <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-muted text-muted-foreground">
        <Icon className="h-5 w-5" aria-hidden="true" />
      </div>
      <h2 className="mt-4 text-[15px] font-semibold text-foreground">{title}</h2>
      <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">{text} This page updates by itself.</p>
      <LectureStatusDetail lecture={lecture} className="mx-auto mt-6 max-w-xs text-left" />
      <Link to={lecturePath(lecture.lecture_id)} className={buttonClasses('secondary', 'sm', 'mt-6')}>
        Read the slides in the meantime
      </Link>
    </Card>
  )
}

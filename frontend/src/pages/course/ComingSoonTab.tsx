import { Layers, ListChecks, MessagesSquare, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { buttonClasses } from '@/components/ui/button'
import { Badge } from '@/components/ui/primitives'

export type ComingSoonFeature = 'flashcards' | 'quiz' | 'tutor'

const FEATURES: Record<ComingSoonFeature, { icon: LucideIcon; title: string; text: string; points: string[] }> = {
  flashcards: {
    icon: Layers,
    title: 'Flashcards',
    text: 'A deck of cards made from each lecture, for quick review.',
    points: [
      'Flip cards and move through the deck at your own pace',
      'Mark cards as known or needing review',
      'Every card links back to its slide',
    ],
  },
  quiz: {
    icon: ListChecks,
    title: 'Practice Quiz',
    text: 'Practice questions written from your lecture, with worked answers.',
    points: [
      'Multiple choice, true/false, short answer and calculation questions',
      'Pick the difficulty and the number of questions',
      'Explanations and slide references after you submit',
    ],
  },
  tutor: {
    icon: MessagesSquare,
    title: 'AI Tutor',
    text: 'Ask questions and get answers grounded in your own course materials.',
    points: [
      '“Explain slide 14 in simpler terms”',
      '“Give me another example like the one on slide 12”',
      'Answers point to the lecture and slide they came from',
    ],
  },
}

/** Placeholder for features that are planned (P1 in SPEC.md) but not built yet. */
export function ComingSoonTab({ feature, courseId }: { feature: ComingSoonFeature; courseId: string }) {
  const { icon: Icon, title, text, points } = FEATURES[feature]
  return (
    <div className="mx-auto max-w-lg rounded-xl border border-dashed border-border-strong/60 px-6 py-12 text-center">
      <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-muted text-muted-foreground">
        <Icon className="h-5 w-5" aria-hidden="true" />
      </div>
      <div className="mt-4 flex items-center justify-center gap-2">
        <h2 className="text-[15px] font-semibold text-foreground">{title}</h2>
        <Badge>Coming soon</Badge>
      </div>
      <p className="mt-1.5 text-sm text-muted-foreground">{text}</p>
      <ul className="mx-auto mt-5 max-w-sm space-y-2 text-left text-[13px] text-muted-foreground">
        {points.map((point) => (
          <li key={point} className="flex gap-2.5">
            <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-border-strong" aria-hidden="true" />
            {point}
          </li>
        ))}
      </ul>
      <p className="mt-6 text-[13px] text-muted-foreground">In the meantime, the study guide covers the same material.</p>
      <Link to={`/courses/${courseId}/study-guide`} className={buttonClasses('secondary', 'sm', 'mt-3')}>
        Open the study guide
      </Link>
    </div>
  )
}

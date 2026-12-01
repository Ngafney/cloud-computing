import {
  BookMarked,
  CircleHelp,
  Eye,
  ListChecks,
  Loader2,
  NotebookText,
  PencilLine,
  Sigma,
  type LucideIcon,
} from 'lucide-react'
import type { ReactNode } from 'react'
import type { Lecture, Slide, WorkedExample } from '@/api/types'
import { LectureStatusDetail } from '@/components/lecture/LectureStatus'
import { Formula, Markdown } from '@/components/Markdown'
import { Button } from '@/components/ui/button'
import { Badge, Callout, Skeleton, SkeletonText } from '@/components/ui/primitives'
import { isActiveStatus } from '@/lib/lecture'

type ExplanationPaneProps = {
  lecture: Lecture
  pageNumber: number
  /** The explanation for this slide, if it has been generated. */
  slide: Slide | undefined
  loading: boolean
  error: string | null
  onRetry: () => void
}

function Section({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children: ReactNode }) {
  return (
    <section className="mt-8">
      <h3 className="flex items-center gap-2 text-[13px] font-semibold uppercase tracking-wide text-muted-foreground">
        <Icon className="h-4 w-4" aria-hidden="true" />
        {title}
      </h3>
      <div className="mt-3">{children}</div>
    </section>
  )
}

function WorkedExampleCard({ example }: { example: WorkedExample }) {
  const fromLecture = example.source === 'lecture'
  return (
    <li className="rounded-xl border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-semibold text-foreground">{example.title || 'Worked example'}</h4>
        {fromLecture ? (
          <Badge tone="accent" title="This example appears on the slide">
            From the lecture
          </Badge>
        ) : (
          <Badge tone="warning" title="Added by the AI to help. It is not in your lecture slides">
            Supplemental
          </Badge>
        )}
      </div>
      {!fromLecture && (
        <p className="mt-1 text-xs text-muted-foreground">
          Added by the AI for extra practice. It is not part of your lecture.
        </p>
      )}

      {example.problem && (
        <div className="mt-3">
          <p className="text-xs font-medium uppercase tracking-wide text-subtle-foreground">Problem</p>
          <Markdown compact className="mt-1">
            {example.problem}
          </Markdown>
        </div>
      )}

      {example.steps.length > 0 && (
        <div className="mt-3">
          <p className="text-xs font-medium uppercase tracking-wide text-subtle-foreground">Steps</p>
          <ol className="mt-1.5 space-y-2">
            {example.steps.map((step, index) => (
              <li key={index} className="flex gap-3">
                <span
                  className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-muted text-[11px] font-semibold tabular-nums text-muted-foreground"
                  aria-hidden="true"
                >
                  {index + 1}
                </span>
                <Markdown compact className="min-w-0 flex-1">
                  {step}
                </Markdown>
              </li>
            ))}
          </ol>
        </div>
      )}

      {example.answer && (
        <div className="mt-3 rounded-lg bg-success-soft px-3 py-2.5">
          <p className="text-xs font-medium uppercase tracking-wide text-success">Answer</p>
          <Markdown compact className="mt-0.5">
            {example.answer}
          </Markdown>
        </div>
      )}
    </li>
  )
}

function SlideExplanation({ slide }: { slide: Slide }) {
  return (
    <>
      <Markdown>{slide.explanation || '_No explanation was generated for this slide._'}</Markdown>

      {slide.unreadable_notes && (
        <Callout tone="warning" title="Part of this slide was hard to read" className="mt-6">
          <Markdown compact>{slide.unreadable_notes}</Markdown>
        </Callout>
      )}

      {slide.visual_description && (
        <Section icon={Eye} title="What the slide shows">
          <Markdown compact>{slide.visual_description}</Markdown>
        </Section>
      )}

      {slide.definitions.length > 0 && (
        <Section icon={BookMarked} title="Definitions">
          <dl className="divide-y divide-border rounded-xl border border-border bg-surface">
            {slide.definitions.map((item, index) => (
              <div key={index} className="px-4 py-3">
                <dt className="text-sm font-semibold text-foreground">
                  <Markdown compact>{item.term}</Markdown>
                </dt>
                <dd className="mt-0.5">
                  <Markdown compact>{item.definition}</Markdown>
                </dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {slide.formulas.length > 0 && (
        <Section icon={Sigma} title="Formulas and notation">
          <ul className="space-y-3">
            {slide.formulas.map((formula, index) => (
              <li key={index} className="rounded-xl border border-border bg-surface p-4">
                <Formula latex={formula.latex} className="overflow-x-auto text-foreground" />
                {formula.meaning && (
                  <Markdown compact className="mt-3">
                    {formula.meaning}
                  </Markdown>
                )}
                {formula.variables.length > 0 && (
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <caption className="sr-only">What each symbol means</caption>
                      <thead>
                        <tr className="border-b border-border text-xs uppercase tracking-wide text-subtle-foreground">
                          <th scope="col" className="w-px whitespace-nowrap py-1.5 pr-6 font-medium">
                            Symbol
                          </th>
                          <th scope="col" className="py-1.5 font-medium">
                            Meaning
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {formula.variables.map((variable, variableIndex) => (
                          <tr key={variableIndex}>
                            <th scope="row" className="whitespace-nowrap py-2 pr-6 align-top font-normal">
                              <Formula latex={variable.symbol} display={false} />
                            </th>
                            <td className="py-2 align-top">
                              <Markdown compact>{variable.meaning}</Markdown>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {slide.worked_examples.length > 0 && (
        <Section icon={PencilLine} title="Worked examples">
          <ul className="space-y-3">
            {slide.worked_examples.map((example, index) => (
              <WorkedExampleCard key={index} example={example} />
            ))}
          </ul>
        </Section>
      )}

      {slide.key_takeaways.length > 0 && (
        <Section icon={ListChecks} title="Key takeaways">
          <ul className="space-y-2">
            {slide.key_takeaways.map((takeaway, index) => (
              <li key={index} className="flex gap-3">
                <span className="mt-[9px] h-1.5 w-1.5 shrink-0 rounded-full bg-primary" aria-hidden="true" />
                <Markdown compact className="min-w-0 flex-1">
                  {takeaway}
                </Markdown>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {slide.questions.length > 0 && (
        <Section icon={CircleHelp} title="Questions to test yourself">
          <ol className="space-y-2">
            {slide.questions.map((question, index) => (
              <li key={index} className="flex gap-3 rounded-lg bg-muted/60 px-3 py-2.5">
                <span className="text-sm font-semibold tabular-nums text-muted-foreground" aria-hidden="true">
                  Q{index + 1}
                </span>
                <Markdown compact className="min-w-0 flex-1">
                  {question}
                </Markdown>
              </li>
            ))}
          </ol>
        </Section>
      )}
    </>
  )
}

/** The right half of the viewer: everything the AI wrote about the current slide. */
export function ExplanationPane({ lecture, pageNumber, slide, loading, error, onRetry }: ExplanationPaneProps) {
  const processing = isActiveStatus(lecture.status)

  return (
    <div className="mx-auto w-full max-w-3xl px-5 py-6 sm:px-8">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <p className="text-[13px] font-medium text-muted-foreground">Slide {pageNumber}</p>
        {slide && (
          <Badge title="How this slide was read by the AI">
            {slide.processing_method === 'multimodal' ? 'Read as image + text' : 'Read as text only'}
          </Badge>
        )}
      </div>
      <h2 className="mt-1 text-xl font-semibold tracking-tight text-foreground">
        {slide?.title || (loading ? 'Loading…' : `Slide ${pageNumber}`)}
      </h2>

      <div className="mt-5">
        {slide ? (
          <SlideExplanation slide={slide} />
        ) : loading ? (
          <div aria-busy="true" aria-label="Loading explanation">
            <SkeletonText lines={5} />
            <Skeleton className="mt-8 h-4 w-40" />
            <SkeletonText lines={3} className="mt-4" />
          </div>
        ) : error ? (
          <Callout
            tone="danger"
            title="We couldn’t load the explanations"
            action={
              <Button variant="secondary" size="sm" onClick={onRetry}>
                Try again
              </Button>
            }
          >
            {error}
          </Callout>
        ) : processing ? (
          <div className="rounded-xl border border-dashed border-border-strong/60 px-6 py-10 text-center">
            <Loader2 className="mx-auto h-5 w-5 animate-spin text-muted-foreground" aria-hidden="true" />
            <p className="mt-3 text-[15px] font-semibold text-foreground">This slide is still being processed</p>
            <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">
              Its explanation will appear here by itself as soon as it is ready. Slides that are done can
              already be read.
            </p>
            <LectureStatusDetail lecture={lecture} className="mx-auto mt-5 max-w-xs text-left" />
          </div>
        ) : lecture.status === 'failed' ? (
          <Callout tone="danger" title="Processing stopped before this slide was explained">
            {lecture.error_message || 'Something went wrong while processing this lecture.'} You can delete the
            lecture and upload the PDF again.
          </Callout>
        ) : (
          <div className="rounded-xl border border-dashed border-border-strong/60 px-6 py-10 text-center">
            <NotebookText className="mx-auto h-5 w-5 text-muted-foreground" aria-hidden="true" />
            <p className="mt-3 text-[15px] font-semibold text-foreground">No explanation for this slide</p>
            <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">
              Nothing was generated for this slide. Try another slide, or check the study guide.
            </p>
          </div>
        )}
      </div>

      {slide && (
        <p className="mt-10 border-t border-border pt-4 text-xs text-subtle-foreground">
          Explanations are written by AI and can contain mistakes. Check anything important against your
          slides or with your instructor.
        </p>
      )}
    </div>
  )
}

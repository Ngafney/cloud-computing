import type { Slide, SlideKind } from '@/api/types'

/** Pure helpers about what kind of slide we are looking at. Covered by slideKind.test.ts. */

const KINDS: ReadonlySet<string> = new Set(['title', 'section', 'filler', 'content', 'incremental'])

/**
 * The kind of a slide. Slides stored before the backend knew about kinds have no
 * `slide_kind`; they (and anything unexpected) are ordinary "content" slides.
 */
export function slideKindOf(slide: Pick<Slide, 'slide_kind'> | undefined): SlideKind {
  const kind = slide?.slide_kind
  return typeof kind === 'string' && KINDS.has(kind) ? kind : 'content'
}

/** Title, section and filler slides have nothing to teach, so they get a compact card. */
export function isLowContentKind(kind: SlideKind): kind is 'title' | 'section' | 'filler' {
  return kind === 'title' || kind === 'section' || kind === 'filler'
}

/** The small label shown above a low-content slide's one-line note. */
export const LOW_CONTENT_LABELS: Record<'title' | 'section' | 'filler', string> = {
  title: 'Title slide',
  section: 'Section divider',
  filler: 'No new material',
}

/**
 * The earlier slide that an incremental slide adds to, or null. Only a whole
 * slide number that comes before this slide counts, so a bad value can never
 * produce a "go to slide" button that leads nowhere.
 */
export function buildsOnOf(slide: Pick<Slide, 'slide_kind' | 'builds_on' | 'slide_number'> | undefined): number | null {
  if (!slide || slideKindOf(slide) !== 'incremental') return null
  const target = slide.builds_on
  if (typeof target !== 'number' || !Number.isInteger(target)) return null
  return target >= 1 && target < slide.slide_number ? target : null
}

/** A few words for screen readers and tooltips on a slide thumbnail, or "" for an ordinary slide. */
export function thumbnailHint(slide: Pick<Slide, 'slide_kind' | 'builds_on' | 'slide_number'> | undefined): string {
  const kind = slideKindOf(slide)
  if (kind === 'incremental') {
    const target = buildsOnOf(slide)
    return target ? `builds on slide ${target}` : 'builds on the previous slide'
  }
  return isLowContentKind(kind) ? LOW_CONTENT_LABELS[kind].toLowerCase() : ''
}

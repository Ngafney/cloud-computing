import { describe, expect, it } from 'vitest'
import type { Slide } from '@/api/types'
import { buildsOnOf, isLowContentKind, LOW_CONTENT_LABELS, meaningfulNote, slideKindOf, thumbnailHint } from './slideKind'

/** A slide as the API returned it before `slide_kind` and `builds_on` existed. */
const oldSlide: Slide = {
  slide_number: 6,
  title: 'Stationary distributions',
  processing_method: 'multimodal',
  explanation: 'An explanation.',
  definitions: [],
  formulas: [],
  worked_examples: [],
  key_takeaways: [],
  questions: [],
  visual_description: '',
  unreadable_notes: '',
}

describe('slideKindOf', () => {
  it('treats slides stored before kinds existed as ordinary content', () => {
    expect(slideKindOf(oldSlide)).toBe('content')
    expect(slideKindOf(undefined)).toBe('content')
    expect(buildsOnOf(oldSlide)).toBeNull()
    expect(thumbnailHint(oldSlide)).toBe('')
  })

  it('passes the known kinds through and falls back to content for anything else', () => {
    for (const kind of ['title', 'section', 'filler', 'content', 'incremental'] as const) {
      expect(slideKindOf({ slide_kind: kind })).toBe(kind)
    }
    expect(slideKindOf({ slide_kind: 'mystery' as never })).toBe('content')
    expect(slideKindOf({ slide_kind: null as never })).toBe('content')
  })

  it('knows which kinds get the compact card', () => {
    expect(['title', 'section', 'filler', 'content', 'incremental'].filter((k) => isLowContentKind(k as never))).toEqual([
      'title',
      'section',
      'filler',
    ])
    expect(LOW_CONTENT_LABELS.section).toBe('Section divider')
  })
})

describe('buildsOnOf', () => {
  const build = (builds_on: unknown, slide_number = 6): Slide => ({
    ...oldSlide,
    slide_number,
    slide_kind: 'incremental',
    builds_on: builds_on as number | null,
  })

  it('returns the earlier slide an incremental slide adds to', () => {
    expect(buildsOnOf(build(5))).toBe(5)
    expect(buildsOnOf(build(1))).toBe(1)
  })

  it('never offers a jump that leads nowhere', () => {
    for (const bad of [null, undefined, 0, -2, 6, 7, 2.5, '5', Number.NaN]) {
      expect(buildsOnOf(build(bad))).toBeNull()
    }
    // Only incremental slides build on something, whatever the field says.
    expect(buildsOnOf({ ...oldSlide, slide_kind: 'content', builds_on: 5 })).toBeNull()
    expect(buildsOnOf({ ...oldSlide, slide_kind: 'section', builds_on: 5 })).toBeNull()
  })
})

describe('thumbnailHint', () => {
  it('says in a few words what is special about a slide', () => {
    expect(thumbnailHint({ slide_number: 6, slide_kind: 'incremental', builds_on: 5 })).toBe('builds on slide 5')
    expect(thumbnailHint({ slide_number: 6, slide_kind: 'incremental', builds_on: null })).toBe(
      'builds on the previous slide',
    )
    expect(thumbnailHint({ slide_number: 1, slide_kind: 'title' })).toBe('title slide')
    expect(thumbnailHint({ slide_number: 4, slide_kind: 'section' })).toBe('section divider')
    expect(thumbnailHint({ slide_number: 9, slide_kind: 'filler' })).toBe('no new material')
    expect(thumbnailHint({ slide_number: 2, slide_kind: 'content' })).toBe('')
  })
})

describe('meaningfulNote', () => {
  it.each(['""', "''", 'None', 'n/a', 'null', 'Nothing unreadable.', 'The slide is fully readable.', '', undefined, null])(
    'hides the placeholder %s',
    (note) => {
      expect(meaningfulNote(note)).toBe('')
    },
  )
  it('keeps a real note', () => {
    expect(meaningfulNote('  The y-axis labels are too small to read. ')).toBe('The y-axis labels are too small to read.')
    expect(meaningfulNote('None of the axis labels are legible.')).toBe('None of the axis labels are legible.')
  })
})

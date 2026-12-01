/**
 * The app's page addresses, in one place. Pure functions, covered by routes.test.ts.
 *
 *   /                              Home
 *   /courses                       all courses
 *   /courses/:courseId             one course: its lectures and the upload box
 *   /courses/:courseId/tutor       the tutor, asked about the whole course
 *   /lectures/:lectureId           one lecture, on its Slides tab (?slide=N)
 *   /lectures/:lectureId/:tab      guide, flashcards, quiz, tutor
 */

export const LECTURE_TABS = [
  { slug: 'slides', label: 'Slides' },
  { slug: 'guide', label: 'Study guide' },
  { slug: 'flashcards', label: 'Flashcards' },
  { slug: 'quiz', label: 'Quiz' },
  { slug: 'tutor', label: 'Ask tutor' },
] as const

export type LectureTab = (typeof LECTURE_TABS)[number]['slug']

export function isLectureTab(value: string | null | undefined): value is LectureTab {
  return LECTURE_TABS.some((tab) => tab.slug === value)
}

/**
 * The tab a lecture address shows. `/lectures/:id` on its own is the Slides
 * tab; a name that is not a tab gives null (the page then goes to Slides).
 */
export function lectureTabFromParam(param: string | undefined): LectureTab | null {
  if (!param) return 'slides'
  return isLectureTab(param) ? param : null
}

type Query = Record<string, string | number | null | undefined>

function withQuery(path: string, query: Query = {}): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== '') params.set(key, String(value))
  }
  const text = params.toString()
  return text ? `${path}?${text}` : path
}

export function coursePath(courseId: string): string {
  return `/courses/${encodeURIComponent(courseId)}`
}

/** The tutor for a whole course. */
export function courseTutorPath(courseId: string, query: Query = {}): string {
  return withQuery(`${coursePath(courseId)}/tutor`, query)
}

/** A lecture, on one of its tabs. The Slides tab is the lecture's own address. */
export function lecturePath(lectureId: string, tab: LectureTab = 'slides', query: Query = {}): string {
  const base = `/lectures/${encodeURIComponent(lectureId)}`
  return withQuery(tab === 'slides' ? base : `${base}/${tab}`, query)
}

/** What each tab of the old course page was called, and the lecture tab that replaced it. */
const LEGACY_SECTIONS: ReadonlyMap<string, LectureTab | null> = new Map<string, LectureTab | null>([
  ['overview', null],
  ['lectures', null],
  ['study-guide', 'guide'],
  ['flashcards', 'flashcards'],
  ['quiz', 'quiz'],
])

/**
 * Where an address from before the redesign leads now, or null when the
 * address is still a page of its own.
 *
 * The course page used to have six tabs (`/courses/:id/overview`, `/lectures`,
 * `/study-guide`, `/flashcards`, `/quiz`, `/tutor`), and the lecture was chosen
 * with `?lecture=`. Everything about one lecture now lives on the lecture
 * page, so an old link that names a lecture goes straight to the matching tab
 * there, and one that doesn't goes to the course.
 */
export function legacyCourseRedirect(courseId: string, section: string | undefined, search: URLSearchParams): string | null {
  const lectureId = search.get('lecture')
  const tab = LEGACY_SECTIONS.get(section ?? '')

  if (section === 'tutor') {
    // The whole-course tutor is still at this address. Only a link about one lecture moves.
    return lectureId ? lecturePath(lectureId, 'tutor', { ask: search.get('ask') }) : null
  }
  if (tab && lectureId) {
    return lecturePath(lectureId, tab, tab === 'quiz' ? { quiz: search.get('quiz') } : {})
  }
  return coursePath(courseId)
}

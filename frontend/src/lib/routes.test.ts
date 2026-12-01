import { describe, expect, it } from 'vitest'
import {
  coursePath,
  courseTutorPath,
  isLectureTab,
  LECTURE_TABS,
  lecturePath,
  lectureTabFromParam,
  legacyCourseRedirect,
} from './routes'

const COURSE = 'course-1'
const LECTURE = '00000000-0000-4000-8000-0000000000a1'

const search = (query = '') => new URLSearchParams(query)

describe('lecture tabs', () => {
  it('lists the tabs in the order they are shown, Slides first', () => {
    expect(LECTURE_TABS.map((tab) => tab.slug)).toEqual(['slides', 'guide', 'flashcards', 'quiz', 'tutor'])
    expect(LECTURE_TABS.map((tab) => tab.label)).toEqual(['Slides', 'Study guide', 'Flashcards', 'Quiz', 'Ask tutor'])
  })

  it('shows Slides when the address names no tab', () => {
    expect(lectureTabFromParam(undefined)).toBe('slides')
    expect(lectureTabFromParam('')).toBe('slides')
  })

  it('recognises each tab by its name in the address', () => {
    for (const { slug } of LECTURE_TABS) {
      expect(lectureTabFromParam(slug)).toBe(slug)
      expect(isLectureTab(slug)).toBe(true)
    }
  })

  it('rejects names that are not tabs, including the old ones', () => {
    for (const name of ['study-guide', 'overview', 'Guide', 'constructor', 'toString', '__proto__']) {
      expect(lectureTabFromParam(name)).toBeNull()
      expect(isLectureTab(name)).toBe(false)
    }
    expect(isLectureTab(null)).toBe(false)
    expect(isLectureTab(undefined)).toBe(false)
  })
})

describe('paths', () => {
  it('builds course addresses', () => {
    expect(coursePath(COURSE)).toBe('/courses/course-1')
    expect(courseTutorPath(COURSE)).toBe('/courses/course-1/tutor')
    expect(courseTutorPath(COURSE, { ask: 'Why?' })).toBe('/courses/course-1/tutor?ask=Why%3F')
  })

  it('gives the Slides tab the address of the lecture itself', () => {
    expect(lecturePath(LECTURE)).toBe(`/lectures/${LECTURE}`)
    expect(lecturePath(LECTURE, 'slides')).toBe(`/lectures/${LECTURE}`)
    expect(lecturePath(LECTURE, 'slides', { slide: 3 })).toBe(`/lectures/${LECTURE}?slide=3`)
  })

  it('names every other tab in the address', () => {
    expect(lecturePath(LECTURE, 'guide')).toBe(`/lectures/${LECTURE}/guide`)
    expect(lecturePath(LECTURE, 'flashcards')).toBe(`/lectures/${LECTURE}/flashcards`)
    expect(lecturePath(LECTURE, 'quiz', { quiz: 'q-9' })).toBe(`/lectures/${LECTURE}/quiz?quiz=q-9`)
    expect(lecturePath(LECTURE, 'tutor', { ask: 'Explain slide 2' })).toBe(`/lectures/${LECTURE}/tutor?ask=Explain+slide+2`)
  })

  it('leaves out empty query values and escapes odd ids', () => {
    expect(lecturePath(LECTURE, 'quiz', { quiz: null })).toBe(`/lectures/${LECTURE}/quiz`)
    expect(lecturePath(LECTURE, 'tutor', { ask: '' })).toBe(`/lectures/${LECTURE}/tutor`)
    expect(lecturePath(LECTURE, 'slides', { slide: undefined })).toBe(`/lectures/${LECTURE}`)
    expect(lecturePath('odd id/with?chars', 'guide')).toBe('/lectures/odd%20id%2Fwith%3Fchars/guide')
    expect(coursePath('a b/c')).toBe('/courses/a%20b%2Fc')
  })
})

describe('addresses from before the redesign', () => {
  it('sends the old Overview and Lectures tabs to the course page', () => {
    expect(legacyCourseRedirect(COURSE, 'overview', search())).toBe('/courses/course-1')
    expect(legacyCourseRedirect(COURSE, 'lectures', search())).toBe('/courses/course-1')
  })

  it('sends an old study-tool link that names a lecture to the matching lecture tab', () => {
    const q = search(`lecture=${LECTURE}`)
    expect(legacyCourseRedirect(COURSE, 'study-guide', q)).toBe(`/lectures/${LECTURE}/guide`)
    expect(legacyCourseRedirect(COURSE, 'flashcards', q)).toBe(`/lectures/${LECTURE}/flashcards`)
    expect(legacyCourseRedirect(COURSE, 'quiz', q)).toBe(`/lectures/${LECTURE}/quiz`)
  })

  it('keeps an open quiz open', () => {
    expect(legacyCourseRedirect(COURSE, 'quiz', search(`lecture=${LECTURE}&quiz=q-9`))).toBe(
      `/lectures/${LECTURE}/quiz?quiz=q-9`,
    )
    // The quiz id means nothing on the other tabs.
    expect(legacyCourseRedirect(COURSE, 'flashcards', search(`lecture=${LECTURE}&quiz=q-9`))).toBe(
      `/lectures/${LECTURE}/flashcards`,
    )
  })

  it('sends an old study-tool link without a lecture to the course page', () => {
    for (const section of ['study-guide', 'flashcards', 'quiz']) {
      expect(legacyCourseRedirect(COURSE, section, search())).toBe('/courses/course-1')
      expect(legacyCourseRedirect(COURSE, section, search('lecture='))).toBe('/courses/course-1')
    }
  })

  it('leaves the course tutor where it is, and moves a question about one lecture to that lecture', () => {
    expect(legacyCourseRedirect(COURSE, 'tutor', search())).toBeNull()
    expect(legacyCourseRedirect(COURSE, 'tutor', search('ask=Why%3F'))).toBeNull()
    expect(legacyCourseRedirect(COURSE, 'tutor', search(`lecture=${LECTURE}`))).toBe(`/lectures/${LECTURE}/tutor`)
    expect(legacyCourseRedirect(COURSE, 'tutor', search(`lecture=${LECTURE}&ask=Explain+slide+7`))).toBe(
      `/lectures/${LECTURE}/tutor?ask=Explain+slide+7`,
    )
  })

  it('sends anything else under a course to the course page', () => {
    expect(legacyCourseRedirect(COURSE, 'nonsense', search())).toBe('/courses/course-1')
    expect(legacyCourseRedirect(COURSE, 'constructor', search(`lecture=${LECTURE}`))).toBe('/courses/course-1')
    expect(legacyCourseRedirect(COURSE, undefined, search())).toBe('/courses/course-1')
  })
})

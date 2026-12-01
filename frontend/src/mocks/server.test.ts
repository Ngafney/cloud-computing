/**
 * Checks that the mock API behaves the way docs/API.md says the real one does,
 * so that previewing in mock mode is a fair rehearsal for the real backend.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import type { Course, Lecture, LoginResponse, Slide, UploadResponse } from '@/api/types'
import { buildUploadForm } from '@/api/upload'
import { MOCK_API_URL } from '@/config'
import { buildsOnOf, slideKindOf } from '@/pages/viewer/slideKind'
import { SAMPLE_COURSE_ID, SAMPLE_LECTURE_ID } from './sampleData'
import { buildSampleLecturePdf } from './samplePdf'
import {
  MOCK_PER_SLIDE_MS,
  MOCK_QUEUE_MS,
  MOCK_STUDY_GUIDE_MS,
  mockFetch,
  mockSettings,
  mockUpload,
  resetMockServer,
} from './server'

let now = Date.parse('2026-03-01T10:00:00Z')
let token = ''

async function call(method: string, path: string, body?: unknown, auth = true): Promise<Response> {
  const headers: Record<string, string> = {}
  if (auth) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  return mockFetch(`${MOCK_API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

async function json<T>(response: Response): Promise<T> {
  return (await response.json()) as T
}

const pdfFile = (name = 'week-1.pdf') => new File(['%PDF-1.4 test'], name, { type: 'application/pdf' })

async function startUpload(filename = 'week-1.pdf'): Promise<UploadResponse> {
  const response = await call('POST', '/lectures/upload', {
    course_id: SAMPLE_COURSE_ID,
    title: 'Week 1',
    filename,
    file_size: 13,
  })
  expect(response.status).toBe(201)
  return json<UploadResponse>(response)
}

beforeEach(async () => {
  now = Date.parse('2026-03-01T10:00:00Z')
  mockSettings.latencyMs = 0
  mockSettings.now = () => now
  mockSettings.readPdfPages = async () => ['Intro to queues', 'Arrival rate', 'Service rate']
  resetMockServer()
  const login = await call('POST', '/auth/login', { email: 'Student@Example.edu', password: 'anything' }, false)
  token = (await json<LoginResponse>(login)).token
})

describe('auth', () => {
  it('accepts any email and password and returns a token, user and expiry', async () => {
    const response = await call('POST', '/auth/login', { email: 'a@b.c', password: 'x' }, false)
    expect(response.status).toBe(200)
    const body = await json<LoginResponse>(response)
    expect(body.token).toBeTruthy()
    expect(body.user.email).toBe('a@b.c')
    expect(Date.parse(body.expires_at)).toBeGreaterThan(now)
  })

  it('answers GET /auth/me for the signed-in user', async () => {
    const response = await call('GET', '/auth/me')
    expect(await json(response)).toMatchObject({ email: 'student@example.edu' })
  })

  it('rejects every other route without a token (401 unauthorized)', async () => {
    for (const path of ['/courses', '/auth/me', '/metrics', `/lectures/${SAMPLE_LECTURE_ID}`]) {
      const response = await call('GET', path, undefined, false)
      expect(response.status).toBe(401)
      expect(await json(response)).toMatchObject({ error: { code: 'unauthorized' } })
    }
  })
})

describe('courses', () => {
  it('lists the sample course with its lecture count', async () => {
    const { courses } = await json<{ courses: Course[] }>(await call('GET', '/courses'))
    expect(courses).toHaveLength(1)
    expect(courses[0]).toMatchObject({ course_id: SAMPLE_COURSE_ID, lecture_count: 2 })
  })

  it('creates, renames and deletes a course', async () => {
    const created = await call('POST', '/courses', { name: '  Stochastic Modeling  ' })
    expect(created.status).toBe(201)
    const course = await json<Course>(created)
    expect(course).toMatchObject({ name: 'Stochastic Modeling', description: '', lecture_count: 0 })

    const renamed = await json<Course>(await call('PATCH', `/courses/${course.course_id}`, { name: 'Queues' }))
    expect(renamed.name).toBe('Queues')

    expect((await call('DELETE', `/courses/${course.course_id}`)).status).toBe(204)
    expect((await call('GET', `/courses/${course.course_id}/lectures`)).status).toBe(404)
  })

  it('validates the name and returns the documented error shape', async () => {
    const response = await call('POST', '/courses', { name: '   ' })
    expect(response.status).toBe(400)
    expect(await json(response)).toMatchObject({ error: { code: expect.any(String), message: expect.any(String) } })
  })

  it('deleting a course deletes its lectures too', async () => {
    expect((await call('DELETE', `/courses/${SAMPLE_COURSE_ID}`)).status).toBe(204)
    expect((await call('GET', `/lectures/${SAMPLE_LECTURE_ID}`)).status).toBe(404)
  })
})

describe('sample lecture', () => {
  it('is completed, with five slides and a study guide', async () => {
    const lecture = await json<Lecture>(await call('GET', `/lectures/${SAMPLE_LECTURE_ID}`))
    expect(lecture).toMatchObject({ status: 'completed', slide_count: 5, processed_slides: 5 })

    const { slides } = await json<{ slides: { slide_number: number }[] }>(
      await call('GET', `/lectures/${SAMPLE_LECTURE_ID}/slides`),
    )
    expect(slides.map((s) => s.slide_number)).toEqual([1, 2, 3, 4, 5])
    expect((await call('GET', `/lectures/${SAMPLE_LECTURE_ID}/slides/2`)).status).toBe(200)
    expect((await call('GET', `/lectures/${SAMPLE_LECTURE_ID}/slides/9`)).status).toBe(404)

    const guide = await json<{ markdown: string }>(await call('GET', `/lectures/${SAMPLE_LECTURE_ID}/study-guide`))
    expect(guide.markdown).toContain("Bayes' Theorem")
  })

  it('hands out a link to a real PDF file', async () => {
    const { url } = await json<{ url: string }>(await call('GET', `/lectures/${SAMPLE_LECTURE_ID}/pdf`))
    expect(url).toMatch(/^blob:/)
  })

  it('shows a build slide and a section divider, so demo mode covers every kind of slide', async () => {
    const { slides } = await json<{ slides: Slide[] }>(await call('GET', `/lectures/${SAMPLE_LECTURE_ID}/slides`))
    expect(slides.map((s) => slideKindOf(s))).toEqual(['content', 'content', 'content', 'incremental', 'section'])
    const [previous, build, section] = [slides[2], slides[3], slides[4]]
    const words = (text: string) => text.split(/\s+/).length

    // The build points at the slide right before it and says only what is new, briefly.
    expect(build).toMatchObject({ builds_on: 3, processing_method: 'multimodal', definitions: [], questions: [] })
    expect(buildsOnOf(build)).toBe(3)
    expect(build.title).toBe(previous.title)
    expect(words(build.explanation)).toBeLessThan(words(previous.explanation) / 2)

    // The section divider needed no AI: a one-line note and empty lists.
    expect(section).toMatchObject({ processing_method: 'skipped', builds_on: null, key_takeaways: [], formulas: [] })
    expect(section.title).toBe('Section: Part 2: Independent Events')
    expect(words(section.explanation)).toBeLessThan(25)

    const lecture = await json<Lecture>(await call('GET', `/lectures/${SAMPLE_LECTURE_ID}`))
    expect(lecture.metrics).toMatchObject({ multimodal_slides: 4, skipped_slides: 1, incremental_slides: 1 })
  })

  it('builds a structurally valid five-page PDF', () => {
    const text = new TextDecoder().decode(buildSampleLecturePdf())
    expect(text.startsWith('%PDF-1.4')).toBe(true)
    expect(text.trimEnd().endsWith('%%EOF')).toBe(true)
    expect(text.match(/\/Type \/Page /g)).toHaveLength(5)
    // Slide 4 is slide 3 again with something added: that is what makes it a "build".
    expect(text.match(/A patient tests positive/g)).toHaveLength(2)
    expect(text.match(/Out of 10,000 patients/g)).toHaveLength(1)
    expect(text.match(/Part 2: Independent Events/g)).toHaveLength(1)
    // The cross-reference table must point at the real start of each object.
    const xrefOffset = Number(/startxref\n(\d+)/.exec(text)![1])
    expect(text.slice(xrefOffset, xrefOffset + 4)).toBe('xref')
    const entries = [...text.slice(xrefOffset).matchAll(/^(\d{10}) 00000 n $/gm)].map((m) => Number(m[1]))
    entries.forEach((offset, index) => {
      expect(text.slice(offset, offset + `${index + 1} 0 obj`.length)).toBe(`${index + 1} 0 obj`)
    })
  })
})

describe('upload flow', () => {
  it('goes from awaiting_upload through processing to completed', async () => {
    const { lecture, upload } = await startUpload()
    expect(lecture).toMatchObject({ status: 'awaiting_upload', slide_count: null, processed_slides: 0 })
    expect(upload.url).toBeTruthy()
    expect(Object.keys(upload.fields).length).toBeGreaterThan(0)

    const progress: number[] = []
    await mockUpload(upload.url, buildUploadForm(upload.fields, pdfFile()), { onProgress: (p) => progress.push(p) })
    expect(progress.at(-1)).toBe(1)
    await Promise.resolve() // let the pretend "S3 event" start processing

    const status = async () =>
      json<{ status: string; slide_count: number | null; processed_slides: number }>(
        await call('GET', `/lectures/${lecture.lecture_id}/status`),
      )
    const slideCount = async () =>
      (await json<{ slides: unknown[] }>(await call('GET', `/lectures/${lecture.lecture_id}/slides`))).slides.length

    expect(await status()).toMatchObject({ status: 'queued' })

    now += MOCK_QUEUE_MS + 100 // past the queue
    expect(await status()).toMatchObject({ status: 'processing', slide_count: 3, processed_slides: 0 })

    now += 2 * MOCK_PER_SLIDE_MS // two slides done
    expect(await status()).toMatchObject({ status: 'processing', slide_count: 3, processed_slides: 2 })
    expect(await slideCount()).toBe(2) // finished slides are available while processing continues
    expect((await call('GET', `/lectures/${lecture.lecture_id}/study-guide`)).status).toBe(404)

    now += MOCK_PER_SLIDE_MS // all slides done, study guide being written
    expect(await status()).toMatchObject({ status: 'generating_study_guide', processed_slides: 3 })
    expect((await call('GET', `/lectures/${lecture.lecture_id}/study-guide`)).status).toBe(404)

    now += MOCK_STUDY_GUIDE_MS
    expect(await status()).toMatchObject({ status: 'completed', processed_slides: 3 })
    expect((await call('GET', `/lectures/${lecture.lecture_id}/study-guide`)).status).toBe(200)
    const done = await json<Lecture>(await call('GET', `/lectures/${lecture.lecture_id}`))
    expect(done.completed_at).not.toBeNull()
    expect(done.metrics.model_invocations).toBeGreaterThan(0)
  })

  it('refuses a form where the file is not the last field', async () => {
    const { upload } = await startUpload()
    const form = new FormData()
    form.append('file', pdfFile())
    for (const [name, value] of Object.entries(upload.fields)) form.append(name, value)
    await expect(mockUpload(upload.url, form)).rejects.toThrow(/last field/)
  })

  it('refuses a form with a missing signed field', async () => {
    const { upload } = await startUpload()
    const fields = Object.fromEntries(Object.entries(upload.fields).filter(([name]) => name !== 'policy'))
    await expect(mockUpload(upload.url, buildUploadForm(fields, pdfFile()))).rejects.toThrow(/policy/)
  })

  it('marks the lecture as failed when the PDF cannot be read', async () => {
    mockSettings.readPdfPages = async () => {
      throw new Error('not a pdf')
    }
    const { lecture, upload } = await startUpload()
    await mockUpload(upload.url, buildUploadForm(upload.fields, pdfFile()))
    await new Promise((resolve) => setTimeout(resolve, 0))
    const failed = await json<Lecture>(await call('GET', `/lectures/${lecture.lecture_id}`))
    expect(failed.status).toBe('failed')
    expect(failed.error_message).toBeTruthy()
  })

  it('enforces the limits from the contract: .pdf only, 25 MB, 20 lectures', async () => {
    const base = { course_id: SAMPLE_COURSE_ID, title: 'T', file_size: 100 }
    expect((await call('POST', '/lectures/upload', { ...base, filename: 'slides.pptx' })).status).toBe(400)
    expect(
      (await call('POST', '/lectures/upload', { ...base, filename: 'a.pdf', file_size: 25 * 1024 * 1024 + 1 })).status,
    ).toBe(413)
    expect((await call('POST', '/lectures/upload', { ...base, course_id: 'nope', filename: 'a.pdf' })).status).toBe(404)

    for (let i = 0; i < 18; i++) await startUpload(`deck-${i}.pdf`) // 2 sample lectures + 18 = 20
    const overLimit = await call('POST', '/lectures/upload', { ...base, filename: 'one-too-many.pdf' })
    expect(overLimit.status).toBe(429)
  })

  it('deletes a lecture', async () => {
    const { lecture } = await startUpload()
    expect((await call('DELETE', `/lectures/${lecture.lecture_id}`)).status).toBe(204)
    expect((await call('GET', `/lectures/${lecture.lecture_id}`)).status).toBe(404)
  })
})

describe('metrics', () => {
  it('returns one row per lecture, as JSON and as CSV', async () => {
    const { lectures } = await json<{ lectures: { lecture_id: string; title: string }[] }>(await call('GET', '/metrics'))
    expect(lectures).toHaveLength(2)

    const csvResponse = await call('GET', '/metrics.csv')
    expect(csvResponse.headers.get('Content-Type')).toContain('text/csv')
    const lines = (await csvResponse.text()).trim().split('\n')
    expect(lines).toHaveLength(3)
    expect(lines[0]).toContain('lecture_id,title,status')
  })
})

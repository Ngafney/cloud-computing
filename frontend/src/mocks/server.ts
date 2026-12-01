/**
 * MOCK MODE ONLY (VITE_USE_MOCK_API=true).
 *
 * An in-memory stand-in for the backend that follows docs/API.md, so the
 * interface can be previewed and tested without AWS. It is loaded with a
 * dynamic import behind the `__USE_MOCK_API__` build constant, so none of it
 * is included in a real build. Everything resets when the page is reloaded.
 */
import type {
  Course,
  Lecture,
  LectureMetrics,
  LectureMetricsRow,
  LectureStatus,
  ProcessingMode,
  Slide,
  StudyGuide,
} from '@/api/types'
import { MAX_PDF_BYTES, MAX_SLIDES_PER_PDF, MOCK_API_URL } from '@/config'
import { cleanLectureTitle, compareTitles, LECTURES_PROCESSED_AT_ONCE } from '@/lib/lecture'
import {
  emptyMetrics,
  placeholderSlide,
  placeholderStudyGuide,
  SAMPLE_COURSE_ID,
  SAMPLE_MODEL_ID,
  SAMPLE_USER_ID,
  sampleCourse,
  sampleFailedLecture,
  sampleLecture,
  sampleLectureMetrics,
  sampleSlides,
  sampleStudyGuide,
} from './sampleData'
import { buildSampleLecturePdf } from './samplePdf'
import { mockTutorChat, mockTutorMetrics } from './tutor'
import { handleStudyRoute, resetStudyMock } from './studyTools'

const MOCK_STORAGE_URL = 'https://mock-storage.studypartner.invalid/upload'
export const MOCK_MAX_LECTURES_PER_USER = 60
const MAX_LECTURES_PER_USER = MOCK_MAX_LECTURES_PER_USER
// "/" never appears in an encoded email, so it is a safe separator.
const TOKEN_PREFIX = 'mock-token/'
const TOKEN_LIFETIME_MS = 12 * 60 * 60 * 1000

/**
 * Simulated processing speed. Slow enough that the progress bar can be seen
 * moving between the 3-second status checks.
 *
 * As on the real backend, only two lectures are processed at once. A third
 * upload waits with status "queued" and a place in line, and starts when one
 * of the two is done (or fails, or is deleted).
 */
/** From getting a slot to the first slide: "Reading the PDF". */
export const MOCK_START_MS = 2000
export const MOCK_PER_SLIDE_MS = 2500
export const MOCK_STUDY_GUIDE_MS = 4000
const START_MS = MOCK_START_MS
const PER_SLIDE_MS = MOCK_PER_SLIDE_MS
const STUDY_GUIDE_MS = MOCK_STUDY_GUIDE_MS

/** Knobs that tests (and only tests) change. */
export const mockSettings = {
  /** Artificial delay per request, so loading states are visible. */
  latencyMs: 250,
  /** Returns the text of each page of an uploaded PDF. Replaced in unit tests. */
  readPdfPages: readPdfPagesWithPdfJs,
  now: () => Date.now(),
}

type Simulation = {
  startedAt: number
  pages: string[]
  /** When set, processing "fails" after this many slides. */
  failAfter: number | null
}

/**
 * A lecture whose file has arrived and that waits for one of the two processing slots.
 * `pages` is null for the short moment in which the file is still being opened.
 */
type Waiting = { since: number; pages: string[] | null }

type LectureRecord = {
  lecture: Lecture
  /** Form fields handed out by POST /lectures/upload, until the file arrives. */
  expectedFields: Record<string, string> | null
  pdf: Blob | null
  pdfUrl: string | null
  /** Set while the lecture waits in line. */
  waiting: Waiting | null
  /** Set once it has a slot: from then on its state follows from the clock. */
  simulation: Simulation | null
  slides: Slide[]
  studyGuide: StudyGuide | null
}

type Database = {
  courses: Map<string, Course>
  lectures: Map<string, LectureRecord>
  /** Slots that were in use by lectures deleted while they were processed: [from, until]. */
  freedSlots: { from: number; until: number }[]
}

let db: Database = seed()

function isoAgo(ms: number): string {
  return new Date(mockSettings.now() - ms).toISOString()
}

function seed(): Database {
  const HOUR = 60 * 60 * 1000
  const courses = new Map<string, Course>()
  const lectures = new Map<string, LectureRecord>()

  courses.set(SAMPLE_COURSE_ID, {
    ...sampleCourse,
    lecture_count: 0,
    created_at: isoAgo(72 * HOUR),
    updated_at: isoAgo(26 * HOUR),
  })

  lectures.set(sampleLecture.lecture_id, {
    lecture: {
      ...sampleLecture,
      course_id: SAMPLE_COURSE_ID,
      status: 'completed',
      processing_mode: 'multimodal',
      slide_count: sampleSlides.length,
      processed_slides: sampleSlides.length,
      error_message: null,
      created_at: isoAgo(26 * HOUR),
      updated_at: isoAgo(26 * HOUR - 21_500),
      completed_at: isoAgo(26 * HOUR - 21_500),
      metrics: sampleLectureMetrics,
    },
    expectedFields: null,
    pdf: null, // drawn the first time it is requested
    pdfUrl: null,
    waiting: null,
    simulation: null,
    slides: sampleSlides,
    studyGuide: {
      markdown: sampleStudyGuide,
      generated_at: isoAgo(26 * HOUR - 21_500),
      model_id: SAMPLE_MODEL_ID,
    },
  })

  lectures.set(sampleFailedLecture.lecture_id, {
    lecture: {
      lecture_id: sampleFailedLecture.lecture_id,
      title: sampleFailedLecture.title,
      original_filename: sampleFailedLecture.original_filename,
      course_id: SAMPLE_COURSE_ID,
      status: 'failed',
      processing_mode: 'multimodal',
      slide_count: null,
      processed_slides: 0,
      error_message: sampleFailedLecture.error_message,
      created_at: isoAgo(48 * HOUR),
      updated_at: isoAgo(48 * HOUR),
      completed_at: null,
      metrics: emptyMetrics(),
    },
    expectedFields: null,
    pdf: null,
    pdfUrl: null,
    waiting: null,
    simulation: null,
    slides: [],
    studyGuide: null,
  })

  return { courses, lectures, freedSlots: [] }
}

/** Test helper: back to the initial sample data. */
export function resetMockServer(): void {
  for (const record of db.lectures.values()) releasePdf(record)
  db = seed()
  resetStudyMock()
}

/* ---------- Simulated processing ---------- */

type Snapshot = { lecture: Lecture; slides: Slide[]; studyGuide: StudyGuide | null }

function slideMethod(mode: ProcessingMode, slideNumber: number): 'text' | 'multimodal' {
  if (mode === 'text') return 'text'
  if (mode === 'multimodal') return 'multimodal'
  return slideNumber % 2 === 0 ? 'text' : 'multimodal' // "hybrid": a pretend mix
}

function inventedMetrics(mode: ProcessingMode, done: number, finished: boolean): LectureMetrics {
  let text = 0
  for (let i = 1; i <= done; i++) if (slideMethod(mode, i) === 'text') text++
  const multimodal = done - text
  const input = text * 900 + multimodal * 2100 + (finished ? 3000 : 0)
  const output = done * 850 + (finished ? 1800 : 0)
  return {
    text_slides: text,
    multimodal_slides: multimodal,
    input_tokens: input,
    output_tokens: output,
    model_invocations: done + (finished ? 1 : 0),
    inference_ms: done * 1200 + (finished ? 3500 : 0),
    retries: 0,
    estimated_cost_usd: Number(((input * 0.06 + output * 0.24) / 1_000_000).toFixed(6)),
    processing_ms: finished ? START_MS + done * PER_SLIDE_MS + STUDY_GUIDE_MS : null,
    model_id: SAMPLE_MODEL_ID,
    deduplicated_from: null,
  }
}

/* ---------- The line for the two processing slots ---------- */

/** When a lecture's pretend processing is over (completed or failed) and its slot is free again. */
function finishTime(simulation: Simulation): number {
  if (simulation.failAfter !== null) return simulation.startedAt + START_MS + simulation.failAfter * PER_SLIDE_MS
  return simulation.startedAt + START_MS + simulation.pages.length * PER_SLIDE_MS + STUDY_GUIDE_MS
}

/** Lectures that wait for a slot, oldest upload first. */
function waitingLine(): LectureRecord[] {
  return [...db.lectures.values()]
    .filter((record) => record.waiting !== null)
    .sort((a, b) => a.lecture.created_at.localeCompare(b.lecture.created_at) || a.waiting!.since - b.waiting!.since)
}

/**
 * Gives free slots to the lectures that have waited longest. A lecture starts
 * at the moment its slot became free, even if nobody asked in between, so the
 * demo does not depend on how often the page happens to ask.
 */
function advanceQueue(): void {
  const now = mockSettings.now()
  for (;;) {
    const next = waitingLine()[0]
    if (!next?.waiting) return
    const pages = next.waiting.pages
    if (!pages) return // its file is still being opened; it keeps its place at the head of the line
    const running = [...db.lectures.values()].flatMap((record) => (record.simulation ? [record.simulation] : []))
    // Not before it joined the line, and not before a lecture that already started (first come, first served).
    const earliest = Math.max(next.waiting.since, ...running.map((simulation) => simulation.startedAt))
    // The slots in use at that moment, by the time each becomes free.
    const busyUntil = [...running.map(finishTime), ...db.freedSlots.map((slot) => slot.until)]
      .filter((until) => until > earliest)
      .sort((a, b) => a - b)
    const startAt =
      busyUntil.length < LECTURES_PROCESSED_AT_ONCE
        ? earliest
        : busyUntil[busyUntil.length - LECTURES_PROCESSED_AT_ONCE]!
    if (startAt > now) return // still waiting, and so is everyone behind it
    next.simulation = {
      startedAt: startAt,
      pages,
      failAfter: /fail/i.test(next.lecture.original_filename) ? Math.min(2, pages.length) : null,
    }
    next.waiting = null
  }
}

/** 1 = next to be processed. null for a lecture that is not waiting. */
function queuePosition(record: LectureRecord): number | null {
  if (!record.waiting) return null
  const index = waitingLine().indexOf(record)
  return index < 0 ? null : index + 1
}

/** Works out what a lecture looks like right now from the time since it got its slot. */
function snapshot(record: LectureRecord): Snapshot {
  const { simulation } = record
  if (!simulation) {
    const position = queuePosition(record)
    const lecture: Lecture = position
      ? { ...record.lecture, status: 'queued', queue_position: position }
      : { ...record.lecture, queue_position: null }
    return { lecture, slides: record.slides, studyGuide: record.studyGuide }
  }
  const lecture: Lecture = { ...record.lecture, queue_position: null }

  const now = mockSettings.now()
  const elapsed = now - simulation.startedAt
  const total = simulation.pages.length
  const mode = lecture.processing_mode
  const iso = (ms: number) => new Date(Math.min(ms, now)).toISOString()
  const slidesUpTo = (count: number) =>
    simulation.pages.slice(0, count).map((text, i) => placeholderSlide(i + 1, text, slideMethod(mode, i + 1)))

  if (elapsed < START_MS) {
    // It has a slot and is opening the file: "Reading the PDF".
    return {
      lecture: { ...lecture, status: 'processing', updated_at: iso(simulation.startedAt) },
      slides: [],
      studyGuide: null,
    }
  }

  const done = Math.min(total, Math.floor((elapsed - START_MS) / PER_SLIDE_MS))
  const base = { ...lecture, slide_count: total }

  if (simulation.failAfter !== null && done >= simulation.failAfter) {
    const failedAt = simulation.startedAt + START_MS + simulation.failAfter * PER_SLIDE_MS
    return {
      lecture: {
        ...base,
        status: 'failed',
        processed_slides: simulation.failAfter,
        error_message:
          'Sample failure (mock mode): the file name contains "fail", so processing was stopped on purpose.',
        updated_at: iso(failedAt),
        metrics: inventedMetrics(mode, simulation.failAfter, false),
      },
      slides: slidesUpTo(simulation.failAfter),
      studyGuide: null,
    }
  }

  if (done < total) {
    return {
      lecture: {
        ...base,
        status: 'processing',
        processed_slides: done,
        updated_at: iso(simulation.startedAt + START_MS + done * PER_SLIDE_MS),
        metrics: inventedMetrics(mode, done, false),
      },
      slides: slidesUpTo(done),
      studyGuide: null,
    }
  }

  const slidesDoneAt = simulation.startedAt + START_MS + total * PER_SLIDE_MS
  if (now - slidesDoneAt < STUDY_GUIDE_MS) {
    return {
      lecture: {
        ...base,
        status: 'generating_study_guide',
        processed_slides: total,
        updated_at: iso(slidesDoneAt),
        metrics: inventedMetrics(mode, total, false),
      },
      slides: slidesUpTo(total),
      studyGuide: null,
    }
  }

  const completedAt = iso(slidesDoneAt + STUDY_GUIDE_MS)
  return {
    lecture: {
      ...base,
      status: 'completed',
      processed_slides: total,
      updated_at: completedAt,
      completed_at: completedAt,
      metrics: inventedMetrics(mode, total, true),
    },
    slides: slidesUpTo(total),
    studyGuide: {
      markdown: placeholderStudyGuide(lecture.title, total),
      generated_at: completedAt,
      model_id: SAMPLE_MODEL_ID,
    },
  }
}

async function readPdfPagesWithPdfJs(file: Blob): Promise<string[]> {
  const { pdfjs, pdfDocumentOptions } = await import('@/lib/pdfjs')
  const task = pdfjs.getDocument({ ...pdfDocumentOptions, data: new Uint8Array(await file.arrayBuffer()) })
  try {
    const doc = await task.promise
    const pages: string[] = []
    for (let i = 1; i <= doc.numPages; i++) {
      const page = await doc.getPage(i)
      const content = await page.getTextContent()
      pages.push(content.items.map((item) => ('str' in item ? item.str : '')).join(' '))
    }
    return pages
  } finally {
    await task.destroy()
  }
}

function failLecture(record: LectureRecord, message: string): void {
  record.simulation = null
  record.waiting = null
  record.lecture = {
    ...record.lecture,
    status: 'failed',
    error_message: message,
    updated_at: new Date(mockSettings.now()).toISOString(),
  }
}

/** Plays the part of the S3 upload event: the stored file joins the line for a processing slot. */
async function startProcessing(record: LectureRecord): Promise<void> {
  if (!record.pdf) return
  const arrivedAt = mockSettings.now()
  record.lecture = { ...record.lecture, status: 'queued', updated_at: new Date(arrivedAt).toISOString() }
  record.waiting = { since: arrivedAt, pages: null } // in line from the moment the file is there
  let pages: string[]
  try {
    pages = await mockSettings.readPdfPages(record.pdf)
  } catch {
    failLecture(record, "This file couldn't be opened as a PDF. It may be damaged or password-protected.")
    return
  }
  if (!db.lectures.has(record.lecture.lecture_id)) return // deleted meanwhile
  if (pages.length === 0) {
    failLecture(record, 'This PDF has no pages.')
    return
  }
  if (pages.length > MAX_SLIDES_PER_PDF) {
    failLecture(
      record,
      `This PDF has ${pages.length} slides. The limit is ${MAX_SLIDES_PER_PDF} slides per lecture.`,
    )
    return
  }
  record.waiting = { since: arrivedAt, pages }
  advanceQueue() // starts at once if one of the two slots is free
}

function releasePdf(record: LectureRecord): void {
  if (record.pdfUrl) URL.revokeObjectURL(record.pdfUrl)
  record.pdfUrl = null
  record.pdf = null
}

/* ---------- HTTP plumbing ---------- */

class HttpError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message)
  }
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const noContent = () => new Response(null, { status: 204 })
const notFound = (what: string) => new HttpError(404, 'not_found', `${what} not found.`)

function sleep(ms: number, signal?: AbortSignal | null): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('Aborted', 'AbortError'))
    const timer = setTimeout(resolve, ms)
    signal?.addEventListener(
      'abort',
      () => {
        clearTimeout(timer)
        reject(new DOMException('Aborted', 'AbortError'))
      },
      { once: true },
    )
  })
}

function readBody(init: RequestInit): Record<string, unknown> {
  if (typeof init.body !== 'string') throw new HttpError(400, 'validation_error', 'A JSON body is required.')
  try {
    const parsed: unknown = JSON.parse(init.body)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) return parsed as Record<string, unknown>
  } catch {
    // fall through
  }
  throw new HttpError(400, 'validation_error', 'The request body is not valid JSON.')
}

function header(init: RequestInit, name: string): string | null {
  return new Headers(init.headers).get(name)
}

function encodeEmail(email: string): string {
  return encodeURIComponent(email)
}

/** Every route except login needs "Authorization: Bearer <token>". Returns the email. */
function requireUser(init: RequestInit): string {
  const value = header(init, 'Authorization') ?? ''
  const token = value.startsWith('Bearer ') ? value.slice(7) : ''
  if (!token.startsWith(TOKEN_PREFIX)) {
    throw new HttpError(401, 'unauthorized', 'Missing or invalid token.')
  }
  try {
    return decodeURIComponent(token.slice(TOKEN_PREFIX.length).split('/')[0] ?? '')
  } catch {
    throw new HttpError(401, 'unauthorized', 'Missing or invalid token.')
  }
}

function getCourse(courseId: string): Course {
  const course = db.courses.get(courseId)
  if (!course) throw notFound('Course')
  return course
}

function getRecord(lectureId: string): LectureRecord {
  const record = db.lectures.get(lectureId)
  if (!record) throw notFound('Lecture')
  return record
}

/** Deletes a lecture. If it held a processing slot, the slot counts as used until this moment. */
function removeLecture(lectureId: string, record: LectureRecord): void {
  const now = mockSettings.now()
  if (record.simulation && finishTime(record.simulation) > now) {
    db.freedSlots.push({ from: record.simulation.startedAt, until: now })
  }
  releasePdf(record)
  db.lectures.delete(lectureId)
}

function withLectureCount(course: Course): Course {
  let count = 0
  for (const record of db.lectures.values()) if (record.lecture.course_id === course.course_id) count++
  return { ...course, lecture_count: count }
}

function cleanName(value: unknown, field: string, max: number, required: boolean): string | undefined {
  if (value === undefined) {
    if (required) throw new HttpError(400, 'validation_error', `"${field}" is required.`)
    return undefined
  }
  if (typeof value !== 'string') throw new HttpError(400, 'validation_error', `"${field}" must be text.`)
  const trimmed = value.trim()
  if (required && !trimmed) throw new HttpError(400, 'validation_error', `"${field}" can't be empty.`)
  if (trimmed.length > max) {
    throw new HttpError(400, 'validation_error', `"${field}" is too long (limit ${max} characters).`)
  }
  return trimmed
}

function metricsRows(): LectureMetricsRow[] {
  return [...db.lectures.values()]
    .map((record) => snapshot(record).lecture)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .map((lecture) => ({
      ...lecture.metrics,
      lecture_id: lecture.lecture_id,
      title: lecture.title,
      status: lecture.status,
      slide_count: lecture.slide_count,
      processing_mode: lecture.processing_mode,
    }))
}

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? '' : String(value)
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

function metricsCsv(): string {
  const columns: (keyof LectureMetricsRow)[] = [
    'lecture_id',
    'title',
    'status',
    'processing_mode',
    'slide_count',
    'text_slides',
    'multimodal_slides',
    'model_id',
    'input_tokens',
    'output_tokens',
    'model_invocations',
    'inference_ms',
    'processing_ms',
    'retries',
    'estimated_cost_usd',
    'deduplicated_from',
  ]
  const lines = [columns.join(',')]
  for (const row of metricsRows()) lines.push(columns.map((column) => csvCell(row[column])).join(','))
  return lines.join('\n') + '\n'
}

/* ---------- Routes ---------- */

function route(method: string, path: string, init: RequestInit): Response {
  advanceQueue()
  const segments = path.split('/').filter(Boolean).map(decodeURIComponent)
  const [a, b, c, d] = segments
  const is = (m: string, length: number) => method === m && segments.length === length

  /* Auth */
  if (a === 'auth' && b === 'login' && is('POST', 2)) {
    const body = readBody(init)
    const email = typeof body.email === 'string' ? body.email.trim().toLowerCase() : ''
    const password = typeof body.password === 'string' ? body.password : ''
    if (!email || !password) {
      throw new HttpError(400, 'validation_error', 'Email and password are required.')
    }
    // Mock mode accepts any email and password.
    return json({
      token: `${TOKEN_PREFIX}${encodeEmail(email)}/${crypto.randomUUID()}`,
      user: { user_id: SAMPLE_USER_ID, email },
      expires_at: new Date(mockSettings.now() + TOKEN_LIFETIME_MS).toISOString(),
    })
  }

  const email = requireUser(init)

  if (a === 'auth' && b === 'me' && is('GET', 2)) {
    return json({ user_id: SAMPLE_USER_ID, email })
  }

  /* Courses */
  if (a === 'courses' && is('GET', 1)) {
    const courses = [...db.courses.values()]
      .map(withLectureCount)
      .sort((x, y) => y.created_at.localeCompare(x.created_at))
    return json({ courses })
  }

  if (a === 'courses' && is('POST', 1)) {
    const body = readBody(init)
    const now = new Date(mockSettings.now()).toISOString()
    const course: Course = {
      course_id: crypto.randomUUID(),
      name: cleanName(body.name, 'name', 120, true)!,
      description: cleanName(body.description, 'description', 500, false) ?? '',
      lecture_count: 0,
      created_at: now,
      updated_at: now,
    }
    db.courses.set(course.course_id, course)
    return json(course, 201)
  }

  if (a === 'courses' && b && is('PATCH', 2)) {
    const course = getCourse(b)
    const body = readBody(init)
    const name = cleanName(body.name, 'name', 120, body.name !== undefined)
    const description = cleanName(body.description, 'description', 500, false)
    const updated: Course = {
      ...course,
      name: name ?? course.name,
      description: description ?? course.description,
      updated_at: new Date(mockSettings.now()).toISOString(),
    }
    db.courses.set(updated.course_id, updated)
    return json(withLectureCount(updated))
  }

  if (a === 'courses' && b && is('DELETE', 2)) {
    getCourse(b)
    for (const [lectureId, record] of db.lectures) {
      if (record.lecture.course_id === b) removeLecture(lectureId, record)
    }
    db.courses.delete(b)
    advanceQueue()
    return noContent()
  }

  if (a === 'courses' && b && c === 'lectures' && is('GET', 3)) {
    getCourse(b)
    const lectures = [...db.lectures.values()]
      .filter((record) => record.lecture.course_id === b)
      .map((record) => snapshot(record).lecture)
      // Alphabetical, numbers counted as numbers ("CH 2" before "CH 10"); the older upload first on a tie.
      .sort((x, y) => compareTitles(x.title, y.title) || x.created_at.localeCompare(y.created_at))
    return json({ lectures })
  }

  /* Lectures */
  if (a === 'lectures' && b === 'upload' && is('POST', 2)) {
    const body = readBody(init)
    const courseId = typeof body.course_id === 'string' ? body.course_id : ''
    getCourse(courseId)
    const title = cleanName(body.title, 'title', 200, true)!
    const filename = cleanName(body.filename, 'filename', 255, true)!
    if (!/\.pdf$/i.test(filename)) {
      throw new HttpError(400, 'invalid_file_type', 'Only .pdf files can be uploaded.')
    }
    const fileSize = body.file_size
    if (typeof fileSize !== 'number' || !Number.isFinite(fileSize) || fileSize <= 0) {
      throw new HttpError(400, 'validation_error', '"file_size" must be a positive number of bytes.')
    }
    if (fileSize > MAX_PDF_BYTES) {
      throw new HttpError(413, 'file_too_large', 'This file is larger than the 25 MB limit.')
    }
    const mode = body.processing_mode ?? 'multimodal'
    if (mode !== 'text' && mode !== 'multimodal' && mode !== 'hybrid') {
      throw new HttpError(400, 'validation_error', '"processing_mode" must be text, multimodal or hybrid.')
    }
    if (db.lectures.size >= MAX_LECTURES_PER_USER) {
      throw new HttpError(
        429,
        'lecture_limit_reached',
        `You've reached the limit of ${MAX_LECTURES_PER_USER} lectures. Delete one to upload another.`,
      )
    }

    const lectureId = crypto.randomUUID()
    const now = new Date(mockSettings.now()).toISOString()
    const lecture: Lecture = {
      lecture_id: lectureId,
      course_id: courseId,
      title,
      original_filename: filename,
      status: 'awaiting_upload',
      queue_position: null,
      processing_mode: mode,
      slide_count: null,
      processed_slides: 0,
      error_message: null,
      created_at: now,
      updated_at: now,
      completed_at: null,
      metrics: emptyMetrics(),
    }
    // Shaped like a real S3 presigned POST. The values are fake.
    const fields: Record<string, string> = {
      key: `users/${SAMPLE_USER_ID}/lectures/${lectureId}/original.pdf`,
      'Content-Type': 'application/pdf',
      'x-amz-algorithm': 'AWS4-HMAC-SHA256',
      'x-amz-credential': 'MOCK/20260101/us-east-1/s3/aws4_request',
      'x-amz-date': '20260101T000000Z',
      policy: 'bW9jay1wb2xpY3k=',
      'x-amz-signature': 'mock-signature',
    }
    db.lectures.set(lectureId, {
      lecture,
      expectedFields: fields,
      pdf: null,
      pdfUrl: null,
      waiting: null,
      simulation: null,
      slides: [],
      studyGuide: null,
    })
    return json({ lecture, upload: { url: MOCK_STORAGE_URL, fields } }, 201)
  }

  if (a === 'lectures' && b && is('GET', 2)) {
    return json(snapshot(getRecord(b)).lecture)
  }

  if (a === 'lectures' && b && is('PATCH', 2)) {
    const record = getRecord(b)
    const body = readBody(init)
    if (typeof body.title !== 'string') throw new HttpError(400, 'validation_error', "'title' must be text.")
    const { title, error } = cleanLectureTitle(body.title)
    if (title === null) throw new HttpError(400, 'validation_error', error)
    // Only the title changes: the lecture keeps waiting, processing or being ready.
    record.lecture = { ...record.lecture, title, updated_at: new Date(mockSettings.now()).toISOString() }
    return json({ ...snapshot(record).lecture, title })
  }

  if (a === 'lectures' && b && is('DELETE', 2)) {
    removeLecture(b, getRecord(b))
    advanceQueue() // a lecture that was being processed leaves its slot to the next one in line
    return noContent()
  }

  if (a === 'lectures' && b && c === 'status' && is('GET', 3)) {
    const { status, slide_count, processed_slides, error_message, queue_position } = snapshot(getRecord(b)).lecture
    return json({ status, slide_count, processed_slides, error_message, queue_position: queue_position ?? null })
  }

  if (a === 'lectures' && b && c === 'pdf' && is('GET', 3)) {
    const record = getRecord(b)
    if (!record.pdf && b === sampleLecture.lecture_id) {
      record.pdf = new Blob([buildSampleLecturePdf() as BlobPart], { type: 'application/pdf' })
    }
    if (!record.pdf) throw notFound('The PDF for this lecture')
    record.pdfUrl ??= URL.createObjectURL(record.pdf)
    return json({ url: record.pdfUrl })
  }

  if (a === 'lectures' && b && c === 'slides' && is('GET', 3)) {
    return json({ slides: snapshot(getRecord(b)).slides })
  }

  if (a === 'lectures' && b && c === 'slides' && d && is('GET', 4)) {
    const slide = snapshot(getRecord(b)).slides.find((s) => s.slide_number === Number(d))
    if (!slide) throw notFound('Slide')
    return json(slide)
  }

  if (a === 'lectures' && b && c === 'study-guide' && is('GET', 3)) {
    const { studyGuide } = snapshot(getRecord(b))
    if (!studyGuide) throw notFound('Study guide')
    return json(studyGuide)
  }

  /* AI tutor: canned answers that cite the sample slides (see ./tutor.ts) */
  if (a === 'chat' && is('POST', 1)) {
    const reply = mockTutorChat(
      readBody(init),
      {
        lecture: (lectureId) => {
          const record = db.lectures.get(lectureId)
          return record ? snapshot(record) : null
        },
        courseLectures: (courseId) =>
          db.courses.has(courseId)
            ? [...db.lectures.values()].filter((r) => r.lecture.course_id === courseId).map(snapshot)
            : null,
      },
      mockSettings.now(),
    )
    return json(reply.body, reply.status)
  }
  /* Flashcards and practice quizzes: see studyTools.ts */
  if (a === 'lectures' && b && (c === 'flashcards' || c === 'quizzes')) {
    const { lecture, slides } = snapshot(getRecord(b))
    const reply = handleStudyRoute({
      method,
      segments: segments.slice(2),
      lecture,
      slides,
      body: () => readBody(init),
      now: mockSettings.now(),
    })
    if (reply) return json(reply.body, reply.status)
  }

  /* Metrics */
  if (a === 'metrics' && is('GET', 1)) return json({ lectures: metricsRows(), tutor: mockTutorMetrics() })
  if (a === 'metrics.csv' && is('GET', 1)) {
    return new Response(metricsCsv(), { status: 200, headers: { 'Content-Type': 'text/csv' } })
  }

  throw new HttpError(404, 'not_found', `No route for ${method} ${path}.`)
}

/** Drop-in replacement for `fetch` against the API base URL. */
export async function mockFetch(url: string, init: RequestInit = {}): Promise<Response> {
  await sleep(mockSettings.latencyMs, init.signal)
  const parsed = new URL(url)
  if (parsed.origin !== new URL(MOCK_API_URL).origin) {
    throw new TypeError(`Mock API: unexpected request to ${parsed.origin}`)
  }
  try {
    return route((init.method ?? 'GET').toUpperCase(), parsed.pathname, init)
  } catch (error) {
    if (error instanceof HttpError) {
      return json({ error: { code: error.code, message: error.message } }, error.status)
    }
    return json({ error: { code: 'internal_error', message: 'Mock API crashed. See the console.' } }, 500)
  }
}

type MockUploadOptions = { onProgress?: (fraction: number) => void; signal?: AbortSignal }

/**
 * Stands in for the S3 presigned POST. It checks the same things S3 would
 * (all signed fields present, `file` last, size, content type) so a mistake in
 * the real upload code shows up in mock mode too.
 */
export async function mockUpload(url: string, form: FormData, options: MockUploadOptions = {}): Promise<void> {
  if (url !== MOCK_STORAGE_URL) throw new Error(`Mock storage: unexpected upload URL ${url}`)

  const entries = [...form.entries()]
  const last = entries[entries.length - 1]
  if (!last || last[0] !== 'file' || typeof last[1] === 'string') {
    throw new Error('Mock storage: "file" must be the last field of the upload form.')
  }
  if (entries.filter(([name]) => name === 'file').length !== 1) {
    throw new Error('Mock storage: the upload form must contain exactly one "file" field.')
  }
  const file = last[1]
  const sent = new Map(entries.slice(0, -1).map(([name, value]) => [name, String(value)]))

  const record = [...db.lectures.values()].find((r) => r.expectedFields?.key === sent.get('key'))
  if (!record?.expectedFields) throw new Error('Mock storage: unknown or already used upload key.')
  for (const [name, value] of Object.entries(record.expectedFields)) {
    if (sent.get(name) !== value) throw new Error(`Mock storage: form field "${name}" is missing or changed.`)
  }
  if (sent.size !== Object.keys(record.expectedFields).length) {
    throw new Error('Mock storage: the upload form has extra fields that were not signed.')
  }
  if (file.size > MAX_PDF_BYTES) throw new Error('Mock storage: EntityTooLarge (limit 25 MB).')

  // Pretend the bytes take a moment to travel.
  const steps = 8
  for (let step = 1; step <= steps; step++) {
    await sleep(mockSettings.latencyMs / 2, options.signal)
    options.onProgress?.(step / steps)
  }

  if (!db.lectures.has(record.lecture.lecture_id)) return // deleted during the upload
  record.expectedFields = null
  record.pdf = file
  void startProcessing(record)
}

/** Test helper: the status a lecture has right now. */
export function mockLectureStatus(lectureId: string): LectureStatus | null {
  advanceQueue()
  const record = db.lectures.get(lectureId)
  return record ? snapshot(record).lecture.status : null
}

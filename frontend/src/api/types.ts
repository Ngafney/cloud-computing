/**
 * Types shared with the backend. These mirror docs/API.md exactly.
 * If the contract changes, update docs/API.md, the backend and this file together.
 */

export type Course = {
  course_id: string
  name: string
  description: string
  lecture_count: number
  created_at: string
  updated_at: string
}

export type LectureStatus =
  | 'awaiting_upload'
  | 'queued'
  | 'processing'
  | 'generating_study_guide'
  | 'completed'
  | 'failed'

export type ProcessingMode = 'text' | 'multimodal' | 'hybrid'

export type LectureMetrics = {
  text_slides: number
  multimodal_slides: number
  input_tokens: number
  output_tokens: number
  model_invocations: number
  inference_ms: number
  retries: number
  estimated_cost_usd: number
  /** started -> completed */
  processing_ms: number | null
  model_id: string
  /** lecture_id the results were copied from, if any */
  deduplicated_from: string | null
  /** title / section / filler slides that got a fixed note instead of an AI call (0 or absent on older data) */
  skipped_slides?: number
  /** "build" slides where only what is new was explained (0 or absent on older data) */
  incremental_slides?: number
}

export type Lecture = {
  lecture_id: string
  course_id: string
  title: string
  original_filename: string
  status: LectureStatus
  /**
   * Place in line while status = "queued": 1 = next to be processed. null otherwise.
   * At most two lectures per student are processed at once; the others wait, oldest upload first.
   */
  queue_position?: number | null
  processing_mode: ProcessingMode
  /** known after processing starts */
  slide_count: number | null
  /** 0..slide_count */
  processed_slides: number
  /** set when status = "failed" */
  error_message: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  metrics: LectureMetrics
}

export type SlideDefinition = { term: string; definition: string }

export type SlideFormula = {
  latex: string
  meaning: string
  variables: { symbol: string; meaning: string }[]
}

export type WorkedExample = {
  title: string
  problem: string
  steps: string[]
  answer: string
  source: 'lecture' | 'supplemental'
}

/**
 * What a slide is. "incremental" is an animation build: the previous slide again with
 * something added. Title, section and filler slides carry a one-line note, not a full explanation.
 */
export type SlideKind = 'title' | 'section' | 'filler' | 'content' | 'incremental'

export type Slide = {
  /** 1-based, the PDF page number */
  slide_number: number
  title: string
  /** "skipped": no AI call was needed, the backend wrote a short fixed note */
  processing_method: 'text' | 'multimodal' | 'skipped'
  /** Missing on slides stored before this field existed: treat that as "content". */
  slide_kind?: SlideKind
  /** Incremental slides only: the slide_number this slide adds to. */
  builds_on?: number | null
  /** Markdown + LaTeX ($...$ inline, $$...$$ block) */
  explanation: string
  definitions: SlideDefinition[]
  formulas: SlideFormula[]
  worked_examples: WorkedExample[]
  key_takeaways: string[]
  /** questions a student could ask or answer about this slide */
  questions: string[]
  /** "" if there's no meaningful visual */
  visual_description: string
  /** "" unless part of the slide was ambiguous or unreadable */
  unreadable_notes: string
}

/* ---- Auth ---- */

export type AuthUser = { user_id: string; email: string }
export type LoginBody = { email: string; password: string }
/** `expires_at` is when the token stops working (ISO-8601 UTC). */
export type LoginResponse = { token: string; user: AuthUser; expires_at: string }

/* ---- Request and response bodies ---- */

export type CoursesResponse = { courses: Course[] }
export type CreateCourseBody = { name: string; description?: string }
export type UpdateCourseBody = { name?: string; description?: string }

export type LecturesResponse = { lectures: Lecture[] }

export type UploadRequestBody = {
  course_id: string
  title: string
  filename: string
  file_size: number
  processing_mode?: ProcessingMode
}

export type PresignedPost = { url: string; fields: Record<string, string> }
export type UploadResponse = { lecture: Lecture; upload: PresignedPost }

export type LectureStatusResponse = {
  status: LectureStatus
  slide_count: number | null
  processed_slides: number
  error_message: string | null
  /** 1 = next to be processed; null unless status = "queued" */
  queue_position?: number | null
}

/** PATCH /lectures/{lecture_id}: 1 to 200 characters after trimming. */
export type RenameLectureBody = { title: string }

export type PdfUrlResponse = { url: string }
export type SlidesResponse = { slides: Slide[] }
export type StudyGuide = { markdown: string; generated_at: string; model_id: string }

export type LectureMetricsRow = LectureMetrics & {
  lecture_id: string
  title: string
  status: LectureStatus
  slide_count: number | null
  processing_mode: ProcessingMode
}
export type MetricsResponse = { lectures: LectureMetricsRow[]; tutor?: TutorDailyMetrics[] }

export type ApiErrorBody = { error: { code: string; message: string } }

/* ---- AI tutor (POST /chat) ---- */

/** Ask about one lecture, or about every finished lecture of a course. */
export type TutorScope = { type: 'lecture'; lecture_id: string } | { type: 'course'; course_id: string }

export type TutorCitation = { lecture_id: string; lecture_title: string; slide_number: number }

/**
 * One earlier turn of the conversation. The browser keeps the conversation
 * (the server stores none of it) and sends the last 6 turns along.
 */
export type ChatTurn = {
  role: 'user' | 'assistant'
  content: string
  /** For assistant turns: the slides that answer cited, so a follow-up knows what "this" means. */
  citations?: { lecture_id: string; slide_number: number }[]
}

export type ChatRequestBody = { question: string; scope: TutorScope; history?: ChatTurn[] }

export type RetrievalMode = 'semantic' | 'keyword' | 'hybrid'

export type ChatUsage = {
  input_tokens: number
  output_tokens: number
  embedding_tokens: number
  retrieval_ms: number
  inference_ms: number
  estimated_cost_usd: number
  retrieval_mode: RetrievalMode
  retrieved_slides: number
  image_attached: boolean
}

export type ChatResponse = {
  /** Markdown + LaTeX, with [Slide N] citations inline */
  answer: string
  citations: TutorCitation[]
  /** false when the answer is not backed by the student's slides */
  supported: boolean
  usage: ChatUsage
  /** questions left today (30 per day, resets at midnight UTC) */
  remaining_today: number
}

/** One day of tutor use, from GET /metrics. */
export type TutorDailyMetrics = {
  day: string
  questions: number
  input_tokens: number
  output_tokens: number
  embedding_tokens: number
  retrieved_slides: number
  retrieval_ms: number
  inference_ms: number
  avg_retrieval_ms: number
  avg_inference_ms: number
  estimated_cost_usd: number
  avg_cost_usd: number
  semantic: number
  keyword: number
  hybrid: number
  images: number
  unsupported: number
}

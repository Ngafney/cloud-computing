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
}

export type Lecture = {
  lecture_id: string
  course_id: string
  title: string
  original_filename: string
  status: LectureStatus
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

export type Slide = {
  /** 1-based, the PDF page number */
  slide_number: number
  title: string
  processing_method: 'text' | 'multimodal'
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
}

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
export type MetricsResponse = { lectures: LectureMetricsRow[] }

export type ApiErrorBody = { error: { code: string; message: string } }

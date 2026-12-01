import { apiJson, apiText } from './http'
import type {
  AuthUser,
  ChatRequestBody,
  ChatResponse,
  LoginBody,
  LoginResponse,
  Course,
  CoursesResponse,
  CreateCourseBody,
  Lecture,
  LectureMetricsRow,
  LecturesResponse,
  LectureStatusResponse,
  MetricsResponse,
  PdfUrlResponse,
  RenameLectureBody,
  Slide,
  SlidesResponse,
  StudyGuide,
  UpdateCourseBody,
  UploadRequestBody,
  UploadResponse,
} from './types'

const id = encodeURIComponent

/** One function per endpoint in docs/API.md. Nothing else talks to the backend. */
export const api = {
  /* Auth */
  /** The only call made without a token. 401 = wrong details, 429 = temporarily locked. */
  login(body: LoginBody): Promise<LoginResponse> {
    return apiJson<LoginResponse>('/auth/login', { method: 'POST', body, auth: false })
  },
  me(signal?: AbortSignal): Promise<AuthUser> {
    return apiJson<AuthUser>('/auth/me', { signal })
  },

  /* Courses */
  async listCourses(signal?: AbortSignal): Promise<Course[]> {
    return (await apiJson<CoursesResponse>('/courses', { signal })).courses
  },
  createCourse(body: CreateCourseBody): Promise<Course> {
    return apiJson<Course>('/courses', { method: 'POST', body })
  },
  updateCourse(courseId: string, body: UpdateCourseBody): Promise<Course> {
    return apiJson<Course>(`/courses/${id(courseId)}`, { method: 'PATCH', body })
  },
  deleteCourse(courseId: string): Promise<void> {
    return apiJson<void>(`/courses/${id(courseId)}`, { method: 'DELETE' })
  },

  /* Lectures */
  async listLectures(courseId: string, signal?: AbortSignal): Promise<Lecture[]> {
    return (await apiJson<LecturesResponse>(`/courses/${id(courseId)}/lectures`, { signal })).lectures
  },
  /** Step 1 of the upload flow: creates the lecture and returns the presigned POST. */
  requestUpload(body: UploadRequestBody): Promise<UploadResponse> {
    return apiJson<UploadResponse>('/lectures/upload', { method: 'POST', body })
  },
  getLecture(lectureId: string, signal?: AbortSignal): Promise<Lecture> {
    return apiJson<Lecture>(`/lectures/${id(lectureId)}`, { signal })
  },
  /** Changes the title. Works in every status, also while the lecture is being processed. */
  renameLecture(lectureId: string, title: string): Promise<Lecture> {
    const body: RenameLectureBody = { title }
    return apiJson<Lecture>(`/lectures/${id(lectureId)}`, { method: 'PATCH', body })
  },
  getLectureStatus(lectureId: string, signal?: AbortSignal): Promise<LectureStatusResponse> {
    return apiJson<LectureStatusResponse>(`/lectures/${id(lectureId)}/status`, { signal })
  },
  /** A presigned link to the original PDF. It only works for 5 minutes. */
  getLecturePdfUrl(lectureId: string, signal?: AbortSignal): Promise<PdfUrlResponse> {
    return apiJson<PdfUrlResponse>(`/lectures/${id(lectureId)}/pdf`, { signal })
  },
  async listSlides(lectureId: string, signal?: AbortSignal): Promise<Slide[]> {
    return (await apiJson<SlidesResponse>(`/lectures/${id(lectureId)}/slides`, { signal })).slides
  },
  getSlide(lectureId: string, slideNumber: number, signal?: AbortSignal): Promise<Slide> {
    return apiJson<Slide>(`/lectures/${id(lectureId)}/slides/${slideNumber}`, { signal })
  },
  getStudyGuide(lectureId: string, signal?: AbortSignal): Promise<StudyGuide> {
    return apiJson<StudyGuide>(`/lectures/${id(lectureId)}/study-guide`, { signal })
  },
  deleteLecture(lectureId: string): Promise<void> {
    return apiJson<void>(`/lectures/${id(lectureId)}`, { method: 'DELETE' })
  },

  /* AI tutor */
  /** One question to the tutor. 429 `tutor_limit_reached` = today's questions are used up. */
  askTutor(body: ChatRequestBody, signal?: AbortSignal): Promise<ChatResponse> {
    return apiJson<ChatResponse>('/chat', { method: 'POST', body, signal })
  },

  /* Metrics */
  async getMetrics(signal?: AbortSignal): Promise<LectureMetricsRow[]> {
    return (await apiJson<MetricsResponse>('/metrics', { signal })).lectures
  },
  getMetricsCsv(): Promise<string> {
    return apiText('/metrics.csv', { accept: 'text/csv' })
  },
}

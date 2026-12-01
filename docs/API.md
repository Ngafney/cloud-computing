# API contract (frontend ↔ backend)

This is the agreement between `frontend/` and `backend/`. If you change it, update both sides **and** this file in the same pull request.

## Basics
- The base URL is the API Lambda's **Function URL**, from the stack output `ApiUrl`. API Gateway is blocked in the lab account.
  - The website Lambda serves `GET /config.json` → `{"apiUrl": "..."}`, and the frontend reads it at start-up.
  - If there's no `config.json`, the frontend falls back to `VITE_API_URL`, which is useful for local development.
- **Auth:** the app has its own simple login, because Cognito is blocked in our lab account (SPEC §17 allows a restricted alternative).
  - Accounts are created by the owner only, with `scripts/create_user.py`. There's no sign-up or password reset in the app.
  - `POST /auth/login {email, password}` returns `{token, user: {user_id, email}, expires_at}`. The token is an HS256 JWT that lasts 12 h.
  - Errors: 401 `invalid_credentials`, and 429 `locked` after 10 failed attempts (a 15-minute lockout).
  - `GET /auth/me` returns `{user_id, email}`.
  - Every other route needs `Authorization: Bearer <token>`. A missing, invalid or expired token gets **401** with code `unauthorized`, and the frontend then sends the user back to sign-in.
  - The backend uses the token's `sub` as `user_id`.
- `VITE_USE_MOCK_API=true` switches the frontend to the offline demo mode, which uses sample data and needs no backend.
- All bodies are JSON. Timestamps are ISO-8601 UTC strings. IDs are UUID v4 strings.
- **Errors** return `{"error": {"code": "<snake_case>", "message": "<human readable>"}}` with the matching HTTP status: 400 validation, 403 not owner, 404 not found, 409 conflict, 413 too large, 429 limit reached, 500 internal.
- Every lecture and course route checks that the item belongs to the caller. If it doesn't, the route returns **404**, so it doesn't reveal that the item exists.

## Objects

```ts
type Course = {
  course_id: string; name: string; description: string;
  lecture_count: number; created_at: string; updated_at: string;
};

type LectureStatus = "awaiting_upload" | "queued" | "processing" | "generating_study_guide" | "completed" | "failed";
type ProcessingMode = "text" | "multimodal" | "hybrid";

type Lecture = {
  lecture_id: string; course_id: string; title: string; original_filename: string;
  status: LectureStatus; processing_mode: ProcessingMode;
  slide_count: number | null;      // known after processing starts
  processed_slides: number;        // 0..slide_count
  error_message: string | null;    // set when status = "failed"
  created_at: string; updated_at: string;
  completed_at: string | null;
  metrics: LectureMetrics;
};

type LectureMetrics = {
  text_slides: number; multimodal_slides: number;
  input_tokens: number; output_tokens: number; model_invocations: number;
  inference_ms: number; retries: number; estimated_cost_usd: number;
  processing_ms: number | null;    // started → completed
  model_id: string;
  deduplicated_from: string | null; // lecture_id the results were copied from, if any
  skipped_slides: number;          // title / section / filler slides: a fixed note, no AI call
  incremental_slides: number;      // "build" slides: only what is new was explained
};

type SlideKind = "title" | "section" | "filler" | "content" | "incremental";

type Slide = {
  slide_number: number;            // 1-based, the PDF page number
  title: string;
  processing_method: "text" | "multimodal" | "skipped";  // "skipped" = no AI call was needed
  slide_kind: SlideKind;           // what the slide is (see "Slide kinds" below)
  builds_on: number | null;        // incremental only: the slide_number this slide adds to
  explanation: string;             // Markdown + LaTeX ($...$ inline, $$...$$ block)
  definitions: { term: string; definition: string }[];
  formulas: { latex: string; meaning: string; variables: { symbol: string; meaning: string }[] }[];
  worked_examples: { title: string; problem: string; steps: string[]; answer: string; source: "lecture" | "supplemental" }[];
  key_takeaways: string[];
  questions: string[];             // questions a student could ask or answer about this slide
  visual_description: string;      // "" if there's no meaningful visual
  unreadable_notes: string;        // "" unless part of the slide was ambiguous or unreadable
};
```

### Slide kinds
Before any AI call the backend looks at the whole deck once and gives every slide a `slide_kind`:

| `slide_kind` | What it is | What the student gets |
|---|---|---|
| `content` | an ordinary slide, and every slide the backend is not sure about | the full explanation: about 80-250 words, at most 3 definitions, only formulas that are on the slide, at most 1 AI-made worked example, 2-4 takeaways, 1-2 questions |
| `incremental` | an "animation build": the previous slide again with something added | a short explanation (about 40-120 words) of **only what is new**. `builds_on` is the slide it adds to; in a chain 8 → 9 → 10 each slide points to the one right before it. The lists are usually empty |
| `title` | the first slide, when it only has a title, names, a date | one or two fixed sentences, empty lists, `processing_method: "skipped"` |
| `section` | a short heading and nothing else | the same; `title` is `"Section: <heading>"` |
| `filler` | "Questions?", "Thank you", an agenda or outline, a blank page | the same |

- `title`, `section` and `filler` slides are written by the backend itself, not by the AI. An `incremental` slide is `"skipped"` too when it adds nothing the backend can read: an exact repeat, or a purely visual change in text-only mode.
- **Old lectures:** slides stored before these fields existed are returned with `slide_kind: "content"` and `builds_on: null`, and the frontend treats a missing field the same way. `skipped_slides` and `incremental_slides` are `0` for them.
- The study guide leaves out title and filler slides and treats a build chain as one slide, cited as "(Slides 8-10)".

## Endpoints

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/courses` | – | `{ courses: Course[] }` |
| POST | `/courses` | `{ name, description? }` | `Course` (201) |
| PATCH | `/courses/{course_id}` | `{ name?, description? }` | `Course` |
| DELETE | `/courses/{course_id}` | – | 204. Also deletes all its lectures and their files |
| GET | `/courses/{course_id}/lectures` | – | `{ lectures: Lecture[] }` (newest first) |
| POST | `/lectures/upload` | `{ course_id, title, filename, file_size, processing_mode? }` | `{ lecture: Lecture, upload: { url, fields } }` (201) |
| GET | `/lectures/{lecture_id}` | – | `Lecture` |
| GET | `/lectures/{lecture_id}/status` | – | `{ status, slide_count, processed_slides, error_message }` |
| GET | `/lectures/{lecture_id}/pdf` | – | `{ url }`: presigned GET for the original PDF (5 min) |
| GET | `/lectures/{lecture_id}/slides` | – | `{ slides: Slide[] }`: the slides processed so far, sorted |
| GET | `/lectures/{lecture_id}/slides/{n}` | – | `Slide` (404 if not processed yet) |
| GET | `/lectures/{lecture_id}/study-guide` | – | `{ markdown, generated_at, model_id }` (404 until completed) |
| DELETE | `/lectures/{lecture_id}` | – | 204. Deletes the record and all S3 objects |
| GET | `/metrics` | – | `{ lectures: (LectureMetrics & {lecture_id, title, status, slide_count, processing_mode})[] }` |
| GET | `/metrics.csv` | – | the same data as `text/csv` |

### Upload flow
1. `POST /lectures/upload`. The server rejects files over 25 MB (413), non-`.pdf` filenames (400), and more than 20 lectures per user (429).
2. The browser sends the file to `upload.url` as `multipart/form-data`: every entry of `upload.fields` first, then `file` last. S3 enforces the size limit and `Content-Type: application/pdf`.
3. The S3 upload event starts processing automatically. The client polls `GET /lectures/{id}/status` every 3 s until the status is `completed` or `failed`.
4. While the status is `processing`, `GET /lectures/{id}/slides` already returns the slides that are done.

### Other error codes the frontend may see
| Status | Codes |
|---|---|
| 400 | `invalid_file_type`, `invalid_json` |
| 404 | `slide_not_ready`, `study_guide_not_ready`, `pdf_not_uploaded` |
| 405 | `method_not_allowed` |
| 429 | `processing_limit_reached` (more than 2 lectures processing at once), `course_limit_reached` (30 courses) |
| 503 | `try_again` |

## Storage layout (backend only)
Everything lives in **one private S3 bucket**. DynamoDB is blocked in the lab account, so S3 is the database too. Concurrent updates are made safe with S3 conditional writes (`If-Match` / `If-None-Match`).
```
users/{user_id}/courses/{course_id}.json             a course
users/{user_id}/lectures/{lecture_id}/lecture.json   lecture record + metrics
users/{user_id}/lectures/{lecture_id}/original.pdf   the upload
users/{user_id}/lectures/{lecture_id}/slides/007.json (a Slide; processed_slides = number of these)
users/{user_id}/lectures/{lecture_id}/analysis.json  slide kinds and builds, made once when processing starts
users/{user_id}/lectures/{lecture_id}/study_guide.md
db/users/{email}.json          sign-in profile (password hash)
db/config/auth_secret.json     token signing secret
db/loginfail/{email}.json      failed sign-in counter (expires after 1 day)
db/spend/{yyyy-mm-dd}.json     daily AI spend guard
```

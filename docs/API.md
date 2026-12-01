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
};

type Slide = {
  slide_number: number;            // 1-based, the PDF page number
  title: string;
  processing_method: "text" | "multimodal";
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

## Flashcards

About 15–30 cards per lecture, scaled to the amount of content (SPEC §2.5). New lectures get their cards automatically at the end of processing, right after the study guide. Older lectures (and lectures whose cards failed) get them on request. Cards are written by the processing function, never by the API call itself, so the client polls.

```ts
type Flashcard = {
  card_id: string;                 // "c01", "c02", ...
  front: string; back: string;     // Markdown + LaTeX ($...$)
  type: "concept" | "definition" | "formula" | "application" | "comparison";
  slide_numbers: number[];         // slides the card is based on; link to /lectures/{id}?slide=N
};

type Flashcards = {
  status: "ready" | "generating" | "not_generated" | "failed";
  cards: Flashcard[];              // [] unless status = "ready"
  generated_at: string | null;
  model_id: string;                // "" until ready
  progress: { [card_id: string]: "known" | "review" };   // only cards the student has marked
  error_message: string | null;    // set when status = "failed"
};
```

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/lectures/{lecture_id}/flashcards` | – | `Flashcards` |
| POST | `/lectures/{lecture_id}/flashcards` | – (no body) | `Flashcards`. **202** with `status: "generating"` when generation was started or is already running; **200** when the cards already exist. Safe to call again |
| PUT | `/lectures/{lecture_id}/flashcards/progress` | `{ card_id, state: "known" \| "review" \| null }` | `{ progress }`: the whole updated map. `null` clears the mark |

- While `status` is `generating`, poll `GET .../flashcards` every 3 s. A generation that has not finished after 20 minutes is reported as `failed`, and `POST` starts it again.
- A failure to write the cards never fails the lecture: the lecture stays `completed` and only `status: "failed"` is recorded here.
- Errors: 409 `lecture_not_ready` (POST before the lecture is `completed`), 404 `flashcards_not_ready` and 404 `card_not_found` (PUT), 400 `validation_error`.

## Practice quiz

The student picks the difficulty, the number of questions and the question types (SPEC §2.6). The quiz is written asynchronously by the processing function. Answers, explanations and rubrics are **not sent to the browser until the quiz has been submitted**.

```ts
type QuestionType = "multiple_choice" | "true_false" | "short_answer" | "computational" | "conceptual";
type Difficulty = "easy" | "medium" | "hard";
type Answer = number | boolean | string;   // choice index (0-based) | true/false | number or text

type QuizSummary = {
  quiz_id: string;
  status: "generating" | "ready" | "failed";
  difficulty: Difficulty;
  count: number;                   // questions in the quiz (the number asked for until it is ready)
  types: QuestionType[];
  created_at: string;
  attempt_count: number;
  best_score: number | null;       // best percent (0..100) over all attempts; null if never submitted
  error_message: string | null;    // set when status = "failed"
};

type Question = {
  question_id: string;             // "q01", "q02", ...
  type: QuestionType;
  prompt: string;                  // Markdown + LaTeX
  choices?: string[];              // multiple_choice only
  slide_numbers: number[];
  difficulty: Difficulty;
  // Only after the quiz has been submitted at least once:
  answer?: Answer;                 // choice index | boolean | number | reference answer (text)
  tolerance?: number;              // computational: accepted relative error, 0.01 = 1 %
  explanation?: string;            // Markdown + LaTeX
  rubric?: string;                 // short_answer and conceptual: what a full answer contains
};

type Quiz = QuizSummary & {
  lecture_id: string; generated_at: string | null; model_id: string;
  submitted: boolean;
  questions: Question[];           // [] unless status = "ready"
  result: QuizResult | null;       // the latest attempt; null until submitted
};

type QuizResult = {
  quiz_id: string; attempt_id: string; submitted_at: string;
  score: { correct: number; incorrect: number; pending: number; total: number; percent: number };
  self_grade_required: boolean;    // true while score.pending > 0
  results: {
    question_id: string; type: QuestionType;
    your_answer: Answer | null;    // null = left blank (or not usable)
    correct: boolean | null;       // null = waiting for the student's own mark
    self_grade_required: boolean;
    self_graded: boolean;
    correct_answer: Answer;
    tolerance?: number;
    explanation: string;
    rubric?: string;
    slide_numbers: number[];
  }[];
};
```

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/lectures/{lecture_id}/quizzes` | `{ difficulty, count, types? }`: `count` is 5..20; `types` defaults to all five (defaults: `"medium"`, `10`) | `{ quiz_id, status: "generating" }` (**202**) |
| GET | `/lectures/{lecture_id}/quizzes` | – | `{ quizzes: QuizSummary[] }` (newest first) |
| GET | `/lectures/{lecture_id}/quizzes/{quiz_id}` | – | `Quiz` |
| POST | `/lectures/{lecture_id}/quizzes/{quiz_id}/submit` | `{ answers: { [question_id]: Answer \| null } }` | `QuizResult`. Stores a new attempt (a quiz can be retaken) |
| PATCH | `/lectures/{lecture_id}/quizzes/{quiz_id}/submit` | `{ self_grades: { [question_id]: boolean }, attempt_id? }` | `QuizResult` with the student's own marks applied. Without `attempt_id` the latest attempt is used |

### Grading
Grading is deterministic and done by the server, with no AI call:
- `multiple_choice`: the chosen index must equal the answer index. `true_false`: the boolean must match.
- `computational`: `|given − answer| ≤ tolerance × |answer|` (relative tolerance, 1 % unless the question says otherwise). A numeric string such as `"0.161"` is accepted; anything else counts as blank.
- `short_answer` and `conceptual` are **not auto-graded**. The result has `correct: null` and `self_grade_required: true` with the reference answer and rubric. The student compares and sends their own mark with `PATCH .../submit`. Auto-graded questions cannot be overruled that way.
- A blank answer is wrong for every type (nothing to self-grade). Unknown question ids are ignored.
- `score.percent` is `correct / total`. While `score.pending > 0` it can still go up.

### How questions are checked before they are stored
- For every `computational` question the model must also return the calculation as an arithmetic expression (for example `0.95*0.01 / (0.95*0.01 + 0.05*0.99)`). The backend computes it with a **safe evaluator** (numbers, `+ - * / // % **`, brackets and a short list of maths functions; never `eval`) and stores **that** value as the answer. A question whose expression cannot be computed is dropped.
- Multiple-choice questions need 3–6 distinct choices and exactly one correct one; "all of the above"-style choices are rejected, and the choices are shuffled.
- A quiz can therefore end up with fewer questions than asked for; `count` then shows the real number. If fewer than 3 usable questions can be written, the quiz is `failed`.

### Limits and errors
- At most **10 new quizzes per user per day** (UTC): 429 `quiz_limit_reached`. Retaking a quiz is not limited. The 20 most recent attempts of a quiz are kept.
- 409 `lecture_not_ready` (lecture not `completed`), 409 `quiz_not_ready` (submit while `generating` or `failed`), 409 `quiz_not_submitted` (PATCH before any submit), 404 `quiz_not_found`, 404 `attempt_not_found`, 400 `validation_error`.
- A quiz that is still `generating` after 20 minutes is reported as `failed`.

### Storage (backend only)
```
users/{user_id}/lectures/{lecture_id}/flashcards.json           { cards, generated_at, model_id }
users/{user_id}/lectures/{lecture_id}/flashcards_progress.json  { progress }
users/{user_id}/lectures/{lecture_id}/quizzes/{quiz_id}.json    a quiz with its answers and attempts
db/usage/quizzes/{yyyy-mm-dd}/{user_id}.json                    quizzes requested by a user that day
```
Deleting a lecture (or its course) deletes its cards, progress and quizzes too. The lecture record also holds `flashcards_status` and, under `metrics.study_tools`, the tokens, model calls and estimated cost of flashcard and quiz generation. Those numbers are kept apart from the lecture's processing metrics, so `GET /metrics` still compares processing runs like for like; they do count towards the daily AI budget.

## Storage layout (backend only)
Everything lives in **one private S3 bucket**. DynamoDB is blocked in the lab account, so S3 is the database too. Concurrent updates are made safe with S3 conditional writes (`If-Match` / `If-None-Match`).
```
users/{user_id}/courses/{course_id}.json             a course
users/{user_id}/lectures/{lecture_id}/lecture.json   lecture record + metrics
users/{user_id}/lectures/{lecture_id}/original.pdf   the upload
users/{user_id}/lectures/{lecture_id}/slides/007.json (a Slide; processed_slides = number of these)
users/{user_id}/lectures/{lecture_id}/study_guide.md
db/users/{email}.json          sign-in profile (password hash)
db/config/auth_secret.json     token signing secret
db/loginfail/{email}.json      failed sign-in counter (expires after 1 day)
db/spend/{yyyy-mm-dd}.json     daily AI spend guard
```

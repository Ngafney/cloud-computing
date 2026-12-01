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
  queue_position: number | null;   // while status = "queued": 1 = next to be processed. null otherwise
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
| GET | `/courses/{course_id}/lectures` | – | `{ lectures: Lecture[] }`, alphabetical by title (see "Lecture order") |
| POST | `/lectures/upload` | `{ course_id, title, filename, file_size, processing_mode? }` | `{ lecture: Lecture, upload: { url, fields } }` (201) |
| GET | `/lectures/{lecture_id}` | – | `Lecture` |
| PATCH | `/lectures/{lecture_id}` | `{ title }` | `Lecture`: renames it (see "Renaming a lecture") |
| GET | `/lectures/{lecture_id}/status` | – | `{ status, slide_count, processed_slides, error_message, queue_position }` |
| GET | `/lectures/{lecture_id}/pdf` | – | `{ url }`: presigned GET for the original PDF (5 min) |
| GET | `/lectures/{lecture_id}/slides` | – | `{ slides: Slide[] }`: the slides processed so far, sorted |
| GET | `/lectures/{lecture_id}/slides/{n}` | – | `Slide` (404 if not processed yet) |
| GET | `/lectures/{lecture_id}/study-guide` | – | `{ markdown, generated_at, model_id }` (404 until completed) |
| DELETE | `/lectures/{lecture_id}` | – | 204. Deletes the record and all S3 objects |
| POST | `/chat` | `ChatRequest` | `ChatResponse`: the AI tutor, see below |
| GET | `/metrics` | – | `{ lectures: (LectureMetrics & {lecture_id, title, status, slide_count, processing_mode})[], tutor: TutorDailyMetrics[] }` |
| GET | `/metrics.csv` | – | the same data as `text/csv`. If the tutor has been used, a second table (`tutor_day,questions,...`) follows after a blank line |

### Upload flow
1. `POST /lectures/upload`. The server rejects files over 25 MB (413), non-`.pdf` filenames (400), and more than 60 lectures per user (429 `lecture_limit_reached`). It **never refuses an upload because other lectures are still being processed**: any number of lectures can be uploaded one after another (a whole course's chapters at once).
2. The browser sends the file to `upload.url` as `multipart/form-data`: every entry of `upload.fields` first, then `file` last. S3 enforces the size limit and `Content-Type: application/pdf`.
3. The S3 upload event starts processing automatically, or puts the lecture in line (next section). The client polls `GET /lectures/{id}/status` every 3 s until the status is `completed` or `failed`.
4. While the status is `processing`, `GET /lectures/{id}/slides` already returns the slides that are done.

### Processing queue
At most **2 lectures per user** are processed at the same time (`MAX_ACTIVE_LECTURES_PER_USER`). This bounds cost and Lambda concurrency. Everything else waits in line:

| `status` | Meaning | `queue_position` |
|---|---|---|
| `awaiting_upload` | the upload link was handed out, the PDF is not in S3 yet. It does not hold a slot and is not in line | `null` |
| `queued` | the PDF is in S3 and the lecture waits for a slot | `1` = next, `2`, `3`, ... |
| `processing`, `generating_study_guide` | it has one of the two slots | `null` |
| `completed`, `failed` | done; its slot went to the lecture that waited longest | `null` |

- The line is per user and **oldest upload first** (`created_at`), across all of the user's courses. Users never wait for each other.
- A waiting lecture starts by itself when a lecture ahead of it completes, fails or is deleted. The client only has to keep polling, as it does for a lecture that is being processed.
- `queue_position` is in every `Lecture` and in the status answer. A course page should refresh `GET /courses/{id}/lectures` every few seconds while one of its lectures is `queued`: one request updates every row's place in line.
- Waiting is never an error and has no time limit. The "stuck for 75 minutes" check (a lecture is then reported as `failed`) only counts from the moment a lecture got its slot.
- The removed error code `processing_limit_reached` (429) is no longer sent.

### Lecture order
`GET /courses/{id}/lectures` returns a course's lectures **in alphabetical order of their titles**, the way a person would sort them: case and accents do not matter, and numbers count as numbers, so "CH 2" comes before "CH 10" and "Lecture 9" before "Lecture 10". Lectures with the same title are ordered by `created_at`, oldest first. The frontend sorts the same way (`localeCompare` with `numeric: true, sensitivity: "base"`), so a renamed or newly uploaded lecture lands in the right place at once. The order in which lectures are *processed* is not affected: that stays oldest upload first.

### Renaming a lecture
`PATCH /lectures/{lecture_id}` with `{ "title": "CH 4: Markov chains" }` returns the updated `Lecture`.

- The title is trimmed and runs of whitespace become one space. It must then be 1 to 200 characters: otherwise 400 `validation_error`. Other fields in the body are ignored.
- It works in every status, also while the lecture waits in line or is being processed, and changes nothing but `title` and `updated_at`.
- Someone else's lecture, or one that does not exist: 404 `not_found`.
- The record is written with an S3 conditional write (`If-Match`) and retried if it changed in between, so a rename never overwrites progress that the processing function saves at the same moment.

### AI tutor

`POST /chat` answers one question from the student's own slides and says which slides the answer comes from. It runs inside the API request and is expected to take a few seconds (the API function's limit is 30 s).

```ts
type ChatRequest = {
  question: string;                // 1 to 1,000 characters
  scope: { type: "lecture"; lecture_id: string }   // one lecture (must be "completed")
       | { type: "course"; course_id: string };    // every completed lecture of the course (the newest 20)
  history?: ChatTurn[];            // earlier turns, oldest first. The server keeps the last 6 and trims each to 1,200 characters
};

type ChatTurn = {
  role: "user" | "assistant";
  content: string;
  citations?: { lecture_id: string; slide_number: number }[];  // optional, assistant turns: echo the citations of that answer
};

type ChatResponse = {
  answer: string;                  // Markdown + LaTeX, with citations inline: "[Slide 14]" or "[Markov Chains · Slide 14]"
  citations: { lecture_id: string; lecture_title: string; slide_number: number }[];
  supported: boolean;              // false = not backed by the student's slides
  usage: {
    input_tokens: number; output_tokens: number;   // the chat model
    embedding_tokens: number;      // embedding the question (0 with keyword retrieval)
    retrieval_ms: number;          // finding the slides (and rendering the slide image, if one was sent)
    inference_ms: number;          // the chat model's answer
    estimated_cost_usd: number;    // chat model + embedding
    retrieval_mode: "semantic" | "keyword" | "hybrid";
    retrieved_slides: number;      // slides given to the model
    image_attached: boolean;       // the original slide image was sent too
  };
  remaining_today: number;         // questions left today for this user
};

type TutorDailyMetrics = {         // one row per UTC day with at least one answer, newest first
  day: string;                     // "2026-12-01"
  questions: number;
  input_tokens: number; output_tokens: number; embedding_tokens: number;
  retrieved_slides: number;
  retrieval_ms: number; inference_ms: number;       // totals
  avg_retrieval_ms: number; avg_inference_ms: number;
  estimated_cost_usd: number; avg_cost_usd: number;
  semantic: number; keyword: number; hybrid: number; // questions per retrieval mode
  images: number;                  // answers that used a slide image
  unsupported: number;             // answers with supported = false
};
```

How it behaves:

- **Grounded.** The model only gets the slides retrieved for this question: up to 6 by similarity, plus every slide the question names ("slide 14", "slides 3-5", "lecture 2 slide 4"), plus the slides cited in the previous answer (for follow-ups). At most 12 slides in total.
- **Citations are checked.** Every entry of `citations`, and every `[Slide N]` marker in `answer`, refers to a slide that was retrieved for this question. Anything else the model cites is removed before the answer is returned.
- **`supported`** is `true` only when the model says the answer is backed by the slides **and** at least one valid citation remains. When it is `false`, the answer says so in its first sentence; general knowledge, if any, follows a line starting with `**Not from your lecture materials:**`. The same label marks examples the tutor made up itself inside a supported answer.
- **`retrieval_mode`.** `semantic` = slide embeddings (Amazon Titan Text Embeddings V2) and cosine similarity. `keyword` = a BM25 keyword search over the same slide text, used when a lecture has no embeddings yet or the embedding model cannot be reached. `hybrid` = a course question where some lectures were searched one way and some the other. A lecture without a search index gets one built in the background on its first question.
- **Slide image.** For a question about a diagram, graph, figure, table or equation, the original slide is rendered from the PDF and sent to the model as well: the slide the question names, or else the best match if it was processed as `multimodal`. Never more than one image.
- **Limit.** 30 questions per user per UTC day (`TutorDailyLimit`). A question that fails on our side does not count. `remaining_today` is the number left after this answer.
- **Privacy.** Conversations are not stored. The browser keeps the history and sends it along; the server keeps only counts, timings and costs per day (`TutorDailyMetrics`).

Errors of `POST /chat`:

| Status | Code | When |
|---|---|---|
| 400 | `validation_error` | no question, more than 1,000 characters, a malformed `scope` or `history` |
| 404 | `not_found` | the lecture or course does not exist or belongs to someone else |
| 409 | `lecture_not_ready` | the lecture is not `completed` yet |
| 409 | `tutor_not_ready` | the course has no completed lecture |
| 429 | `tutor_limit_reached` | today's questions are used up (resets at midnight UTC) |
| 429 | `ai_budget_reached` | the project's daily AI budget is used up |
| 503 | `try_again` | the model was busy or its answer was unusable: ask again |
| 503 | `tutor_unavailable` | the chat model cannot be used (the owner must check Bedrock access) |

### Other error codes the frontend may see
| Status | Codes |
|---|---|
| 400 | `invalid_file_type`, `invalid_json` |
| 404 | `slide_not_ready`, `study_guide_not_ready`, `pdf_not_uploaded` |
| 405 | `method_not_allowed` |
| 429 | `lecture_limit_reached` (60 lectures per user), `course_limit_reached` (30 courses) |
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
  status: "ready" | "queued" | "generating" | "not_generated" | "failed";
                                   // "queued": asked for before the lecture finished processing (see below)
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
| POST | `/lectures/{lecture_id}/flashcards` | – (no body) | `Flashcards`. **202** with `status: "generating"` when generation was started or is already running, or with `status: "queued"` when the lecture has not finished processing yet; **200** when the cards already exist. Safe to call again |
| PUT | `/lectures/{lecture_id}/flashcards/progress` | `{ card_id, state: "known" \| "review" \| null }` | `{ progress }`: the whole updated map. `null` clears the mark |

- While `status` is `generating` or `queued`, poll `GET .../flashcards` every 3 s. A generation that has not finished after 20 minutes is reported as `failed`, and `POST` starts it again.
- **Asking early.** `POST` for a lecture that is still `queued`, `processing` or `generating_study_guide` is accepted: the request is recorded and the answer has `status: "queued"`. The cards are written by themselves as soon as the lecture is `completed` (the status then goes `generating` → `ready`). Waiting has no time limit. If the lecture fails instead, the status goes back to `not_generated`. New lectures get their cards at the end of processing anyway, so asking early mainly matters when that is switched off.
- A failure to write the cards never fails the lecture: the lecture stays `completed` and only `status: "failed"` is recorded here.
- Errors: 409 `lecture_not_ready` (POST for a lecture that is `failed`, or whose PDF never arrived: `awaiting_upload`), 404 `flashcards_not_ready` and 404 `card_not_found` (PUT), 400 `validation_error`.

## Practice quiz

The student picks the difficulty, the number of questions and the question types (SPEC §2.6). The quiz is written asynchronously by the processing function. Answers, explanations and rubrics are **not sent to the browser until the quiz has been submitted**.

```ts
type QuestionType = "multiple_choice" | "true_false" | "short_answer" | "computational" | "conceptual";
type Difficulty = "easy" | "medium" | "hard";
type Answer = number | boolean | string;   // choice index (0-based) | true/false | number or text

type QuizSummary = {
  quiz_id: string;
  status: "queued" | "generating" | "ready" | "failed";   // "queued": waits for the lecture to finish processing
  difficulty: Difficulty;
  count: number;                   // questions in the quiz (the number asked for until it is ready)
  types: QuestionType[];
  created_at: string;
  attempt_count: number;
  requested_count: number;        // how many the student asked for; count can be lower when the lecture runs short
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
| POST | `/lectures/{lecture_id}/quizzes` | `{ difficulty, count, types? }`: `count` is 5..20; `types` defaults to all five (defaults: `"medium"`, `10`) | `{ quiz_id, status }` (**202**). `status` is `"generating"`, or `"queued"` when the lecture has not finished processing yet |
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

### Asking for quizzes early, and several at once
- **Several quizzes can be requested one after another**, also while an earlier one is still being written. Each request is its own quiz with its own background job; there is no "one at a time" rule. Each appears in `GET .../quizzes`.
- **Asking early.** `POST` for a lecture that is still `queued`, `processing` or `generating_study_guide` is accepted: the quiz is stored with `status: "queued"` and its questions are written by themselves as soon as the lecture is `completed` (`queued` → `generating` → `ready`). Poll the list or the quiz every 3 s while a quiz is `queued` or `generating`.
- A queued quiz counts towards the daily limit when it is requested. It cannot be submitted (409 `quiz_not_ready`). Waiting has no time limit: the 20-minute "stuck" check starts when writing starts.
- If the lecture fails, its queued quizzes are shown as `failed` with an `error_message` saying so.

### Limits and errors
- At most **10 new quizzes per user per day** (UTC): 429 `quiz_limit_reached`. Retaking a quiz is not limited. The 20 most recent attempts of a quiz are kept.
- 409 `lecture_not_ready` (the lecture is `failed`, or its PDF never arrived: `awaiting_upload`), 409 `quiz_not_ready` (submit while `queued`, `generating` or `failed`), 409 `quiz_not_submitted` (PATCH before any submit), 404 `quiz_not_found`, 404 `attempt_not_found`, 400 `validation_error`.
- A quiz that is still `generating` 20 minutes after writing started is reported as `failed`.

### Storage (backend only)
```
users/{user_id}/lectures/{lecture_id}/flashcards.json           { cards, generated_at, model_id }
users/{user_id}/lectures/{lecture_id}/flashcards_progress.json  { progress }
users/{user_id}/lectures/{lecture_id}/quizzes/{quiz_id}.json    a quiz with its answers and attempts
db/usage/quizzes/{yyyy-mm-dd}/{user_id}.json                    quizzes requested by a user that day
```
Deleting a lecture (or its course) deletes its cards, progress and quizzes too. The lecture record also holds `flashcards_status` (`"queued"` while an early request waits), `quizzes_waiting` (a quiz was requested before the lecture was completed) and, under `metrics.study_tools`, the tokens, model calls and estimated cost of flashcard and quiz generation. Those numbers are kept apart from the lecture's processing metrics, so `GET /metrics` still compares processing runs like for like; they do count towards the daily AI budget.

## Storage layout (backend only)
Everything lives in **one private S3 bucket**. DynamoDB is blocked in the lab account, so S3 is the database too. Concurrent updates are made safe with S3 conditional writes (`If-Match` / `If-None-Match`).
The processing queue has no storage of its own: it is the `status`, `created_at`, `queued_at` and `started_at` of the lecture records (how it works: `backend/README.md`, "The processing queue").
```
users/{user_id}/courses/{course_id}.json             a course
users/{user_id}/lectures/{lecture_id}/lecture.json   lecture record + metrics
users/{user_id}/lectures/{lecture_id}/original.pdf   the upload
users/{user_id}/lectures/{lecture_id}/slides/007.json (a Slide; processed_slides = number of these)
users/{user_id}/lectures/{lecture_id}/analysis.json  slide kinds and builds, made once when processing starts
users/{user_id}/lectures/{lecture_id}/study_guide.md
users/{user_id}/lectures/{lecture_id}/embeddings.json  AI tutor search index: {model_id, dims, items: [{slide_number, title, text_for_retrieval, vector}]}
users/{user_id}/tutor/usage/{yyyy-mm-dd}.json          AI tutor: questions asked that day and totals (no questions or answers)
users/{user_id}/queue_kick.json                        processing queue: which waiting lectures the API started itself, and when
db/users/{email}.json          sign-in profile (password hash)
db/config/auth_secret.json     token signing secret
db/loginfail/{email}.json      failed sign-in counter (expires after 1 day)
db/spend/{yyyy-mm-dd}.json     daily AI spend guard
```

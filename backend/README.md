# StudyPartner AI: backend and infrastructure

Developer notes for the Python backend (`backend/`), the website function (`web/`),
the deployment template (`template.yaml`) and the helper scripts (`scripts/`).

This covers the required MVP (P0 in SPEC.md §16): upload a lecture PDF, get an AI
explanation for every slide and a study guide, with cost and latency recorded.
The AI tutor and flashcards + practice quizzes (P1) are built on top of it, see
"AI tutor" and [Flashcards and practice quizzes](#flashcards-and-practice-quizzes) below.

The API itself is described in [docs/API.md](../docs/API.md). That file is the contract
with the frontend; this code implements it.

## What runs where

```text
Browser
  |  https://<WebsiteUrl>            Web Lambda (web/app.py): serves the built frontend
  |                                  and GET /config.json -> {"apiUrl": "..."}
  |  https://<ApiUrl>                API Lambda (handlers/api.py): every API route
  |        |-- reads/writes JSON records and files --> S3 data bucket (private)
  |        `-- returns a presigned upload form
  |  POST the PDF straight to S3  -----------------> users/<user>/lectures/<id>/original.pdf
                                                          |  "object created" event
                                                          v
                                     Processing Lambda (handlers/process.py)
                                       start    -> take a processing slot, or wait in line ("queued");
                                                   check the PDF, reuse old results if identical
                                       batch    -> explain a few slides with Amazon Bedrock
                                       batch    -> ... (the function invokes itself for the next step)
                                       finalize -> write the study guide, mark "completed"
```

Three Lambda functions, one S3 bucket, Amazon Bedrock, CloudWatch Logs. Nothing has a
fixed monthly cost.

## AWS Academy constraints (for the case-study write-up)

The lab account's organisation policy **denies** several services we planned to use.
Each one was replaced by something that is allowed. These are real trade-offs and belong
in the write-up.

| Planned (SPEC §4) | Status in the lab | What we use instead | What we lose / the trade-off |
|---|---|---|---|
| API Gateway | denied | **Lambda Function URL** for the API | No request throttling, usage plans or gateway-level auth. The function checks the sign-in token itself, and app limits apply (sign-in lockout, upload limits, daily AI budget). |
| Amazon Cognito | denied | **Own e-mail + password sign-in** (`auth.py`) | We store password hashes ourselves (PBKDF2, 310,000 rounds). No MFA, password reset e-mails or hosted sign-in page. Accounts are created by the owner with `scripts/create_user.py`. |
| DynamoDB | denied | **JSON documents in S3** (`repo.py`) | No queries or indexes: lists are "list a folder, then read each file" (fine for 60 lectures per user, not for thousands). Updates use S3 conditional writes (ETag + `If-Match`) instead of atomic counters, so a busy record is retried. Each read is an S3 request (slower than DynamoDB). |
| SQS + dead-letter queue | denied | **Asynchronous Lambda invocations**: the processor invokes itself for the next batch | No queue we can inspect and no dead-letter queue. Lambda retries a failed step twice; the code counts attempts and marks the lecture `failed` on the third failure. A lecture that got its slot and then made no progress for 75 minutes is also reported as `failed`. Lambda stops self-invocation chains after about 16 steps, so we keep a lecture to about 10. Lectures that have to wait their turn are held in line by the app itself, see "The processing queue". |
| CloudFront | denied | **A Lambda that serves the frontend** (`web/app.py`) | No CDN or edge caching, and no custom domain. Files are limited to about 4 MB each. Hashed assets are cached by the browser for a year, which keeps repeat visits fast. |
| IAM | allowed | One small role per function (created by the stack) | Nothing lost. If a different account cannot create roles, pass `ExecutionRoleArn` (see below). |

Still as planned: S3 (private bucket), Lambda, Bedrock (Nova Lite), CloudWatch Logs, AWS SAM.

## Folder layout

```text
template.yaml, samconfig.toml     the whole deployment (AWS SAM). Only the owner deploys.
backend/
  src/requirements.txt            what gets packaged into the API and processing functions
  src/studypartner/
    config.py                     every setting, read from environment variables
    handlers/api.py               API routes, ownership checks, limits
    handlers/process.py           the processing pipeline (start / batch / finalize)
    auth.py                       password hashing, signed tokens, login lockout
    repo.py                       records as JSON in S3, with optimistic concurrency
    lecture_queue.py              who gets a processing slot and who waits in line (no SQS)
    storage.py                    S3 key layout, presigned URLs, conditional writes
    bedrock.py                    Bedrock wrapper (Converse + embeddings): budget guard, retries, cost
    generation.py                 one page -> Slide; slides -> study guide
    prompts.py                    system prompts and untrusted-content markers
    validation.py                 turns the model's reply into the Slide shape, or rejects it
    pdf.py                        PyMuPDF: validate, extract text, render, complexity heuristic
    slide_analysis.py             one look at the whole deck: title / section / filler slides and builds
    invoker.py                    "run the next step" (async Lambda invoke)
    tutor/                        the AI tutor (POST /chat)
      index.py                      one search index per lecture (embeddings.json)
      retrieval.py                  cosine similarity, BM25 keyword fallback, "slide 14" parsing
      prompts.py                    the grounded-tutor prompt
      answer.py                     checks the model's citations, drops invented ones
      usage.py                      daily question limit and daily metrics
      service.py                    ties it together
    study/                        flashcards and practice quizzes (see below)
  tests/                          offline tests (no AWS needed)
web/app.py                        static file server for the built frontend
scripts/                          owner tools: smoke test, create user, try the pipeline, build the website
```

## Running the tests

Python 3.11 or newer. Nothing in the tests talks to AWS.

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt     # Windows
# .venv/bin/python -m pip install -r requirements-dev.txt       # macOS / Linux
.venv/Scripts/python -m pytest
```

About 1,015 tests, 60 seconds. AWS is replaced by small in-memory fakes (`tests/fakes.py`):
an S3 that understands ETags and conditional writes, a Bedrock that returns scripted
answers, and a Lambda client that records invocations. `test_s3_with_moto.py` repeats the
key S3 checks against the `moto` library (skipped if moto is not installed).
`test_template.py` guards the template: no fixed-cost resources, least-privilege roles,
settings that match the code.

Optional template check, also offline: `.venv/Scripts/cfn-lint ../template.yaml`.

Windows note: if the repo sits in a very deep folder, `pip` can fail with "path too long".
Use a shorter path (or `subst S: <repo folder>` and work from `S:`).

## How processing works

1. **Upload.** `POST /lectures/upload` checks the limits, writes `lecture.json` with status
   `awaiting_upload` and returns a presigned S3 form. S3 itself enforces the size limit and
   `Content-Type: application/pdf`. An upload is never refused because other lectures are
   still being processed: when the file is in S3 the lecture is `queued`.
2. **Start** (S3 event, or a "start" message for a lecture that waited). The lecture needs one
   of the user's two processing slots first: without one it stays `queued` and this step ends
   (see "The processing queue" below). With a slot it opens the PDF with PyMuPDF. A file that is not a PDF, is
   password-protected or has more than 50 pages fails with a readable `error_message`.
   The SHA-256 of the file is compared with the user's earlier **completed** lectures:
   same file, same mode and same model means the slides and guide are **copied** and the
   lecture completes at zero AI cost (`metrics.deduplicated_from`).
   Otherwise the deck is looked at once (see "Slide awareness" below), the result is
   stored as `analysis.json`, the status becomes `processing` and the first batch is sent.
3. **Batch.** For each slide that is not yet in S3: look up its kind in `analysis.json`,
   choose the method (below), call Bedrock unless the slide needs no AI, validate the
   JSON, write `slides/007.json`, update progress. Then send the next batch, or `finalize`.
4. **Finalize.** Checks that every slide exists (if not, goes back and fills the gap),
   sends compact notes of the slides to the model (filler left out, builds collapsed),
   writes `study_guide.md` and sets `completed` with `completed_at` and `processing_ms`.

Method per slide:

| Lecture mode | Slide is sent as |
|---|---|
| `text` | extracted text only. A slide with no extractable text gets an honest notice instead of a model call. |
| `multimodal` (default) | a JPEG of the slide (longest side `IMAGE_MAX_PX`) plus the extracted text |
| `hybrid` | text only, unless the slide looks visual: large embedded image, many vector drawings, a table, a lot of math symbols, garbled text extraction, or no text at all (`pdf.analyse_page`, threshold `HYBRID_THRESHOLD`) |

The hybrid heuristic is deliberately simple and must be judged with the experiment in
SPEC §13. The score and reasons are logged for every slide.

### Slide awareness

Students told us three things: title and "Questions?" slides got long explanations,
explanations were too long in general, and "animation builds" (the same slide shown
again with one more bullet) were explained from scratch every time. So before any
model call, `slide_analysis.analyse_deck` gives every slide a kind:

| Kind | How it is recognised | What happens |
|---|---|---|
| `title` | the first slide, at most 40 words, heading not at the very top, no bullets, sentences, math, picture or diagram | a fixed one-line note, **no model call** |
| `section` | at most 12 words in at most 3 short lines, and nothing else on the slide | the same |
| `filler` | "Questions?", "Thank you", "Q&A" and the like; an "Outline" or "Agenda" slide with short entries; a blank page | the same |
| `incremental` | the previous slide's heading and at least 90 % of its words are still there, something was added, and the tiny pictures of the two pages are mostly the same | a short "what is new" explanation. The model gets the earlier slide's **title and key takeaways** (not its text), the added text and, in multimodal or hybrid mode, the image |
| `content` | everything else, and everything the rules are not sure about | the full explanation, with a tightened prompt |

How the check works, and why it is cheap:

- **Text.** Lines with their font size and position (PyMuPDF). Page numbers, and lines
  that repeat in the top or bottom margin of most pages (headers, footers), are ignored.
- **A tiny picture.** Every page is rendered once as a 96-pixel grayscale image. Two
  consecutive pages are compared pixel by pixel. That catches builds that only add a
  drawn shape, a highlight or a picture, and it stops two slides that merely share words
  from being taken for a build. The same pictures show whether a slide draws anything of
  its own besides its text and the deck's template (a diagram, a sketch).
- **Conservative.** A wrong "skip" costs the student an explanation, so anything with a
  picture, a diagram, a formula, bullets or a full sentence stays `content`, and so does
  a page that cannot be read. If the analysis itself fails, every slide is `content`.
- **Cost.** About 0.2 s for 50 slides and no AI call. The result is stored once
  (`analysis.json`, a few kB) and read by every later batch.

Also part of this change:

- **Focused explanations.** The slide prompt asks for about 80-250 words in proportion to
  the slide, at most 3 definitions, only formulas that are on the slide, at most 1 AI-made
  example, 2-4 takeaways and 1-2 questions. `validation.py` enforces these sizes whatever
  the model returns. The output limit went from 2,000 to 1,500 tokens (600 for a build).
- **Study guide.** Title and filler slides are left out and a build chain becomes one
  note ("Slides 8-10"), so the guide's input is smaller and does not repeat itself.
- **Deduplication.** `prompts.PROCESSING_VERSION` is stored on every lecture and is part
  of the duplicate check, so a file that was processed with the old prompts is processed
  again when it is uploaded again. Lectures that already exist are left as they are.
  Bump the constant whenever a prompt or these rules change what gets stored.
- **Metrics.** `skipped_slides` and `incremental_slides` are counted per lecture, and
  every `slide_processed` log line carries `slide_kind` (and `builds_on` for a build).

Wrong guesses to watch for in the experiment (SPEC §13): a slide with only a heading and
one short line without punctuation in the middle of the page is taken for a section
divider; an unlabelled sketch that is too faint or too thin to show at 96 pixels could be
missed; two different slides with the same heading and at least 90 % of the same words
are taken for a build. `SLIDE_ANALYSIS_ENABLED=false` switches the whole feature off.

### The processing queue (without SQS)

A student can drop a whole course's chapters at once. All of them are uploaded, but at most
`MAX_ACTIVE_LECTURES_PER_USER` (2) lectures of one user are processed at the same time: that
bounds the Bedrock spend and the number of parallel Lambda runs. The rest wait. SQS is blocked
in the lab account, so there is no queue service. **The line is the lecture records
themselves** (`lecture_queue.py`):

| Status | Holds a slot? | |
|---|---|---|
| `awaiting_upload` | no | the upload link was handed out, the PDF is not in S3. Never counted, so an abandoned upload cannot block anything |
| `queued` | no | the PDF is in S3 and the lecture waits. The API shows its place as `queue_position` (1 = next) |
| `processing`, `generating_study_guide` | yes | unless it is "stuck" (no progress for 75 minutes): a dead lecture must not block the line |
| `completed`, `failed` | no | |

The line is per user and oldest upload first (`created_at`). Different users never wait for
each other.

**Taking a slot is one conditional write.** `LectureQueue.claim_waiting` lists the user's
lectures, and while a slot is free it moves the lecture at the head of the line from `queued`
to `processing` with `If-Match` on its `lecture.json`. Whoever wins that write sends the
lecture's `{"type": "start"}` message; everybody else sees the lecture as taken and looks
again. So two lectures finishing at the same moment can never start the same waiting lecture
twice. If the message cannot be sent, the slot is handed back (`processing` → `queued`). A
second "start" for a lecture that is already running does no paid work: the lease lets one
invocation in, and finished slides and the study guide are never redone. One race a write on
a single record cannot see (an older upload joins the line between "look" and "take") is
caught right after the write: more lectures hold a slot than the limit allows, so the taker
steps back and looks again.

**Who looks for a free slot:**

1. *The upload event.* The S3 event for a new PDF runs `start`. With a free slot (and nobody
   older waiting) the lecture takes it and is processed in the same invocation. Otherwise it
   is marked `queued` (and `upload_seen`) and the invocation ends without doing any work.
2. *A lecture that finishes.* When a lecture completes (also as a copy of an earlier upload)
   or fails, the processing function gives its slot to the oldest waiting lecture and sends
   that lecture's "start" message.
3. *The API*, as the safety net and for deletions. Deleting a lecture or a course frees a
   slot. And whenever the API lists lectures (`GET /courses`, `GET /courses/{id}/lectures`)
   or reports on a waiting lecture (`GET /lectures/{id}`, `.../status`) and sees a free slot
   next to a waiting lecture, it takes the slot and sends the "start" itself. The browser
   asks every few seconds while something waits, so a lost invocation costs a few seconds.
   - A fresh upload is left to its own S3 event for `QUEUE_KICK_GRACE_S` (15 s), so the API
     and the event do not start two chains for the same lecture.
   - The same lecture is started by the API at most once per `QUEUE_KICK_INTERVAL_S` (60 s).
     The marker is one small file per user, `users/<user>/queue_kick.json`. It is only read
     when there really is something to start, so normal polling costs nothing extra.
   - A lecture that got a slot but whose first step never ran (no slide count, no lease, for
     `QUEUE_RESTART_AFTER_S` = 5 minutes) is sent its "start" again.

**Why the API matters: Lambda's loop detection.** Lambda stops a chain of invocations of the
same function after about 16 (recursive loop detection), without an error. One lecture needs
up to 11 (start, 8 batches, finalize, flashcards). A finished lecture that started the next
one, which starts the next one, would be cut off in the middle of the second or third
lecture, and that lecture would sit in "processing" until it is reported as stuck. So every
message carries `hops`, its position in the chain, and a finished lecture only hands over
inside its own chain while a whole lecture still fits (`hops + 11 <= MAX_CHAIN_HOPS`, default
16). Otherwise it logs `queue_handoff_deferred` and leaves the lecture `queued`; the API
starts it on the student's next request, which begins a new chain. The consequence: with the
app open, a long line drains by itself; **with the app closed, the lectures already being
processed finish, a short one (up to about 15 slides) still starts the next, and the rest
wait until the student opens the app again.** Nothing is lost and nothing fails. If the owner ever sets recursive loop detection
to "Allow" for the processing function, `MAX_CHAIN_HOPS=0` switches the check off and the
whole line drains without the browser.

**"Stuck" lectures.** Waiting has no time limit. The 75-minute check only looks at lectures
that hold a slot, and taking the slot writes `updated_at`, so the clock starts then.

Log events: `lecture_queued`, `lecture_dequeued` (with `hops`; `stage: "api"` when the API did
it), `queue_handoff_deferred`, `queue_start_not_sent`, `lecture_restarted`, `queue_error`.

Safety nets:

- **Idempotent.** Every step can run twice without paying twice: existing slides are
  skipped and an existing study guide is not regenerated.
- **One worker per lecture.** `lecture.json` carries a short lease, so a duplicate event
  cannot process the same slides in parallel.
- **Bounded retries.** Bedrock throttling and 5xx errors: up to 4 retries with exponential
  backoff. Invalid JSON from the model: one retry, then the slide gets a clearly marked
  notice instead of failing the whole lecture. A failing step: Lambda retries twice, then
  the lecture is marked `failed`.
- **Never past the timeout.** A batch stops and hands the rest to a new invocation when
  less than 150 s remain; no model call is started that could outlive the function.
- **Daily budget.** Before every model call the day's estimated spend
  (`db/spend/<date>.json`) is compared with `DAILY_BUDGET_USD`. Over the limit, the
  lecture fails with a clear message and nothing is retried. Setting `DailyBudgetUsd=0`
  stops all AI calls. This complements AWS Budgets alerts; it does not replace them.
- **Untrusted documents.** Slide text and images are passed as data between random
  markers; the system prompt tells the model to explain them and never follow them.
  Model output is validated before it is stored.

## AI tutor (`POST /chat`)

The tutor answers a question about one lecture or a whole course, using only the slides
it retrieves for that question (retrieval-augmented generation, SPEC §6). The request
and response shapes are in [docs/API.md](../docs/API.md).

```text
question -> check scope + ownership -> take one of today's 30 question slots (S3, conditional write)
         -> embed the question (Titan Text Embeddings V2, 512 numbers)
         -> rank every indexed slide in scope by cosine similarity (plain Python)
         -> + slides named in the question ("slide 14") + slides cited in the previous answer
         -> prompt with those slides' notes (+ at most one slide image) -> Nova Lite
         -> check every citation against the retrieved slides -> answer, citations, usage
```

**The search index.** Each lecture has one file, `users/<user>/lectures/<id>/embeddings.json`:
for every content slide a short text (title, the start of the explanation, key takeaways,
definitions, what each formula means; at most 1,500 characters) and its embedding, rounded
to 4 decimals (about 6 KB per slide, under 300 KB for a 50-slide lecture). Title, section
and filler slides (`slide_kind`) are left out; a slide without `slide_kind` counts as content.

- New lectures: built at the end of `finalize`, after the study guide and after the lecture
  is marked `completed`. It can never fail or delay a lecture: any problem ends as
  `tutor_index_status` on the lecture record (`ready`, `keyword_only`, `failed`) and a log line.
- Existing lectures: built lazily. The first question about a lecture without an index is
  answered by keyword search, and the API asks the processing function to build the index
  (`{"type": "embed", ...}`, at most once per lecture every 10 minutes).
- Rebuilding is free when nothing changed (the file stores a hash of the indexed text).

**Why no vector database.** A course is at most 20 lectures of 50 slides: 1,000 vectors.
Ranking 1,000 vectors in plain Python takes about 15 ms on a laptop (measured; the
keyword fallback about 170 ms), so the search itself is small next to the 20 S3 reads
and the model call, and it costs nothing when idle. End-to-end retrieval time on Lambda
is not measured yet: it is reported as `retrieval_ms` on every answer.
OpenSearch (or any vector service) has a fixed hourly cost, is
blocked in the lab account, and would only pay off at a scale this project does not have
(SPEC §5: "do not provision a dedicated vector database until the application requires one").
The trade-off: every question reads the index files again (a warm function keeps them in
memory), and there is no approximate search, so this does not scale to large libraries.

**Keyword fallback.** If a lecture has no embeddings yet, or Titan cannot be reached
(not enabled, throttled, daily budget), the same slide text is searched with BM25 instead,
so the tutor keeps working. `usage.retrieval_mode` says which one was used
(`semantic`, `keyword`, or `hybrid` for a course with both kinds of lecture), and it is
part of the one log line per request.

**Grounding and citations.** The prompt tells the model to use only the given slides, to
cite them as `[Slide 14]` / `[Lecture title · Slide 14]`, and to say clearly when the
slides do not cover the question. Slide notes are untrusted data between random markers,
exactly as in slide processing. The model returns JSON; afterwards every citation (in the
list and in the text) is checked against the slides that were actually retrieved, and
anything else is removed. `supported` is true only if at least one valid citation remains.

**Slide image.** For a question about a diagram, graph, figure, table or equation, one
page of the original PDF is rendered and sent along: the slide named in the question, or
the best match if it was processed as `multimodal`. Never more than one image.

**Limits.** 30 questions per user per UTC day (`TutorDailyLimit`), counted in
`users/<user>/tutor/usage/<day>.json` with a conditional write before the model is called;
a failed request gives the slot back. Answers are capped at 900 output tokens, the prompt
at 12 slides, and the whole request at one model call with one retry (the API function
has 30 s). Tutor calls count towards the daily AI budget like every other Bedrock call.

**Privacy.** No question, answer or conversation is stored or logged. The browser keeps
the history and sends the last 6 turns along. The server keeps daily counts only.

**Cost per question (estimate from the configured prices, not yet measured).** A typical
question sends about 4,000 input tokens (prompt, six slides' notes, outline) and gets
about 300 back: 4.0 × $0.00006 + 0.3 × $0.00024 ≈ **$0.0003**. With a full history, twelve
slides and an image it stays under **$0.001**. Embedding the question is about
$0.0000004, and indexing a 30-slide lecture about $0.0002. At 30 questions a day that is
roughly one cent per active student per day. Replace these with the measured numbers from
`GET /metrics` (`tutor`) after the first real session.

**Not verified yet (needs the deployed app):** answer quality, real latency, and the
similarity threshold (`TUTOR_MIN_SIMILARITY`, default 0.15), which was chosen without
real Titan scores. If too few or too many slides are retrieved, tune it from the
`retrieved_slides` numbers.

## Flashcards and practice quizzes

Everything for these two features lives in `src/studypartner/study/`; the rest of the
backend only has a few hook lines (`handlers/api.py`, `handlers/process.py`).

```text
study/settings.py    limits and token budgets (environment variables, see below)
study/content.py     which slides are used: title / section / filler slides are skipped and an
                     "incremental" chain is represented by its final slide (`slide_kind`, `builds_on`)
study/prompts.py     system prompts: grounded in the slide notes + study guide, cite slide numbers,
                     "**Supplemental:**" for added material, untrusted-content rule
study/validate.py    model reply -> validated cards / questions (also salvages a cut-off reply)
study/safe_eval.py   safe arithmetic evaluator for numeric answers (never `eval`)
study/generate.py    the bounded model loops
study/quiz.py        deterministic grading and the public views (answers hidden until submitted)
study/store.py       S3 keys and documents
study/jobs.py        processing-function side
study/routes.py      API side
```

How it runs:

- **The API never generates flashcards or quizzes itself** (a generation call can take longer than the API's 30 s limit). `POST /lectures/{id}/flashcards`
  and `POST /lectures/{id}/quizzes` record the request and invoke the processing function
  asynchronously with `{"type": "flashcards", ...}` or `{"type": "quiz", ..., "quiz_id"}`.
- **New lectures** get their flashcards inside the `finalize` step, right after the lecture
  is marked `completed`, so no extra invocation is added to the chain. If fewer than 150 s
  are left, or the model has a temporary problem, the cards move to one follow-up
  `flashcards` invocation instead. A failure never fails the lecture: it is recorded as
  `flashcards_status: "failed"` and the student can ask again from the Flashcards tab.
- **Asking early.** A student does not have to wait for processing to finish before asking
  for flashcards or a quiz. For a lecture that is still `queued`, `processing` or
  `generating_study_guide` the API only stores the request: `flashcards_status: "queued"` on
  the lecture record, or a quiz document with `status: "queued"` plus `quizzes_waiting` on the
  lecture record. Nothing is invoked. The write that marks the lecture `completed` turns
  queued flashcards into `generating` in the same step, and right after it the processing
  function starts every queued quiz (`queued` → `generating`, one conditional write each,
  then the job message). A lecture that completes as a copy of an earlier upload does the
  same. If the processing function could not do it, the API does when the student next opens
  the quiz or the list. A queued quiz is never "stuck" (its 20-minute clock starts with
  `generation_started_at`), and if the lecture fails it is shown as failed. Only a lecture
  that will never finish by itself (`failed`, or `awaiting_upload`) is still refused with 409.
- **Several quizzes at once.** Each request is its own quiz document and its own job, so
  quizzes can be asked for one after another; the daily limit is the only cap.
- **Idempotent and bounded**, like the rest of the pipeline: one worker at a time (the
  lecture lease for flashcards, a lease inside the quiz document for a quiz), existing
  results are never regenerated, invalid model output gets one retry, and a job that keeps
  failing is marked `failed` after three runs. A quiz job that is retried keeps the
  questions it already paid for. A lecture that was deduplicated reuses the cards of the
  lecture it was copied from.
- **Numeric answers are re-computed.** For a computational question the model must return
  the calculation as an expression; `safe_eval` computes it and that value is stored as the
  answer. A question whose expression cannot be computed is dropped (and topped up by a
  further, bounded model call). Mismatches with the model's own number are counted in the
  `quiz_questions_checked` log line.
- **Grading uses no AI**: multiple choice and true/false exactly, numbers with a relative
  tolerance of 1 %, short and conceptual answers by the student (self-grade).
- **Cost.** Every call goes through the shared Bedrock wrapper, so the daily budget applies.
  Tokens and cost are stored on the lecture under `metrics.study_tools`, apart from the
  processing metrics, so the text / multimodal / hybrid comparison of SPEC §13 is not
  distorted by how many quizzes a student generated. A typical call is about the size of
  a study-guide call. At most 10 quizzes per user per day.

Optional environment variables (defaults in `study/settings.py`; they are not template
parameters, set them on the functions if you need to change one):

| Variable | Default | Meaning |
|---|---|---|
| `FLASHCARDS_ON_FINALIZE` | `true` | make the cards when a lecture finishes processing |
| `FLASHCARDS_MIN` / `FLASHCARDS_MAX` | `15` / `30` | size of a deck |
| `FLASHCARDS_MAX_OUTPUT_TOKENS`, `QUIZ_MAX_OUTPUT_TOKENS` | `5000` | output limit per model call |
| `MAX_QUIZZES_PER_DAY` | `10` | per user, UTC day |
| `QUIZ_MIN_QUESTIONS` / `QUIZ_MAX_QUESTIONS` | `5` / `20` | allowed `count` |
| `QUIZ_QUESTIONS_PER_CALL` | `10` | larger quizzes are written in several calls |
| `QUIZ_NUMERIC_TOLERANCE` | `0.01` | relative tolerance for numeric answers |
| `STUDY_STALE_GENERATION_S` | `1200` | "generating" for longer than this is shown as failed |

## Sign-in

- `POST /auth/login {email, password}` returns `{token, user, expires_at}`. The token is
  an HS256 JWT valid for 12 hours; the frontend sends `Authorization: Bearer <token>`.
- Every other route returns `401 {"error": {"code": "unauthorized"}}` without a valid token.
- Wrong password and unknown e-mail give the same answer (`401 invalid_credentials`).
  Ten failures lock that e-mail for 15 minutes (`429 locked`).
- The signing key is 32 random bytes created on first use (`db/config/auth_secret.json`).
  Deleting that object signs everybody out.
- Create accounts with `python scripts/create_user.py --email someone@example.com`
  (`--reset` sets a new password and keeps the person's data).

## Settings

Set through `template.yaml` parameters (override with `sam deploy --parameter-overrides Name=value`).

| Template parameter | Environment variable | Default | Meaning |
|---|---|---|---|
| `BedrockModelId` | `BEDROCK_MODEL_ID` | `us.amazon.nova-lite-v1:0` | model for slides sent as images |
| `TextModelId` | `TEXT_MODEL_ID` | `us.amazon.nova-lite-v1:0` | model for text-only slides and the study guide |
| `PriceInputPer1KTokensUsd` | `PRICE_INPUT_PER_1K_USD` | `0.00006` | used for cost estimates. Verify on the Bedrock pricing page. |
| `PriceOutputPer1KTokensUsd` | `PRICE_OUTPUT_PER_1K_USD` | `0.00024` | same |
| `DailyBudgetUsd` | `DAILY_BUDGET_USD` | `2` | app-level daily AI spending limit (UTC day) |
| `MaxSlidesPerPdf` | `MAX_SLIDES_PER_PDF` | `50` | |
| `MaxPdfMb` | `MAX_PDF_MB` | `25` | |
| `MaxLecturesPerUser` | `MAX_LECTURES_PER_USER` | `60` | lectures a user may keep. How many are processed at once is a different limit (2, see below) |
| `SlidesPerBatch` | `SLIDES_PER_BATCH` | `5` | slides per invocation (raised automatically for decks over 40 slides) |
| `ImageMaxPx` | `IMAGE_MAX_PX` | `1024` | smaller is cheaper |
| `ProcessingMode` | `DEFAULT_PROCESSING_MODE` | `multimodal` | used when an upload does not choose a mode |
| `EmbeddingModelId` | `EMBEDDING_MODEL_ID` | `amazon.titan-embed-text-v2:0` | embeddings for the tutor's slide search |
| `PriceEmbeddingPer1KTokensUsd` | `PRICE_EMBEDDING_PER_1K_USD` | `0.00002` | used for cost estimates. Verify on the Bedrock pricing page. |
| `TutorDailyLimit` | `TUTOR_DAILY_LIMIT` | `30` | tutor questions per user per UTC day; `0` switches the tutor off |
| `AllowedOrigin` | (CORS only) | `*` | see below |
| `ExecutionRoleArn` | (IAM only) | empty | see below |

More knobs with sensible defaults live in `config.py` (output token limits, retry counts,
hybrid threshold, token lifetime, lockout, and the tutor's `TUTOR_TOP_K`,
`TUTOR_MIN_SIMILARITY`, `TUTOR_MAX_OUTPUT_TOKENS`).

The processing queue has its own knobs there (environment variables without a template
parameter):

| Environment variable | Default | Meaning |
|---|---|---|
| `MAX_ACTIVE_LECTURES_PER_USER` | `2` | lectures of one user processed at the same time; the rest wait in line |
| `MAX_CHAIN_HOPS` | `16` | Lambda's limit on a chain of self-invocations. A finished lecture starts the next one itself only while a whole lecture (11 hops) still fits. `0` = no check |
| `QUEUE_KICK_GRACE_S` | `15` | how long the API leaves a fresh upload to its own S3 event |
| `QUEUE_KICK_INTERVAL_S` | `60` | the API starts the same waiting lecture at most this often |
| `QUEUE_RESTART_AFTER_S` | `300` | a lecture that got a slot but never began is sent its "start" again after this |

Slide awareness has its own knobs there. They are environment variables without a
template parameter, so the defaults apply unless the owner adds them to the function:

| Environment variable | Default | Meaning |
|---|---|---|
| `SLIDE_ANALYSIS_ENABLED` | `true` | `false` treats every slide as `content` (the old behaviour) |
| `SLIDE_MAX_OUTPUT_TOKENS` | `1500` | output limit for a full explanation |
| `INCREMENTAL_MAX_OUTPUT_TOKENS` | `600` | output limit for a "what is new" explanation |
| `TITLE_MAX_WORDS` | `40` | a first slide with more words is not a title slide |
| `SECTION_MAX_WORDS` | `12` | a slide with more words is not a section divider or a closing slide |
| `AGENDA_MAX_WORDS` | `60` | an "Outline" slide with more words is explained normally |
| `LOWCONTENT_MAX_DRAWINGS` | `3` | more vector shapes than this (beyond what every page has) may be a diagram |
| `LOWCONTENT_MAX_INK` | `0.003` | share of the tiny picture a slide may draw besides text, thin lines and the template |
| `INCREMENTAL_MIN_KEPT` | `0.9` | share of the previous slide's words that must still be there |
| `INCREMENTAL_MAX_ADDED_RATIO` | `0.6` | if more than this share of the words is new, it is a new slide |
| `INCREMENTAL_MAX_CHANGED` | `0.35` | share of the tiny picture that may differ from the previous slide |
| `INCREMENTAL_MIN_PRESERVED` | `0.85` | share of the previous slide's ink that must be untouched when the two slides share fewer than 8 words (so two sketches under one heading are not a build) |
| `INCREMENTAL_MIN_CHANGE` | `0.001` | below this the two slides look identical (a repeated slide) |
| `ANALYSIS_THUMB_PX`, `ANALYSIS_PIXEL_DELTA` | `96`, `12` | size of the tiny picture, and how many grey levels count as "changed" |

**CORS is `*` on purpose.** Sign-in uses bearer tokens, not cookies, so another website
cannot use a visitor's session, and uploads need a presigned URL. A fixed origin would
also create a circular reference (the website needs the API address and the API would
need the website address).

**Cost estimate.** One price pair is used for both models. If `TextModelId` is a
different, cheaper model, the estimate for text slides will be too high. Image input is
billed as input tokens, so it is already included in the measured token counts.

## IAM: two options

1. **Default: the stack creates the roles.** Leave `ExecutionRoleArn` empty. Three small
   roles are created (API, processing, website), each limited to exactly what its
   function needs.
2. **Reuse an existing role.** If an account cannot create roles:
   `sam deploy --parameter-overrides ExecutionRoleArn=arn:aws:iam::<account>:role/<name>`.
   All three functions then use that role and no role is created. It must trust
   `lambda.amazonaws.com` and allow:

| Needed by | Actions | On |
|---|---|---|
| all | `logs:CreateLogStream`, `logs:PutLogEvents` | the `/aws/lambda/<stack>-*` log groups |
| API, processing | `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` | `arn:aws:s3:::<stack>-data-<account>/*` |
| API, processing | `s3:ListBucket` | `arn:aws:s3:::<stack>-data-<account>` |
| processing | `bedrock:InvokeModel` | the Nova foundation models and the `us.amazon.nova-*` inference profile |
| processing | `lambda:InvokeFunction` | the `<stack>-process` function (itself) |
| API (tutor) | `bedrock:InvokeModel` | the same Nova models and inference profile |
| API, processing (tutor) | `bedrock:InvokeModel` | `arn:aws:bedrock:<region>::foundation-model/amazon.titan-embed-text-v2:0` |
| API (tutor) | `lambda:InvokeFunction` | the `<stack>-process` function (to build a missing search index, to start flashcard and quiz jobs, and to start a lecture that waited in line) |

## Deploying (owner only)

Agents never deploy (AGENTS.md). From the repo root, for example in AWS CloudShell:

```bash
# 0. once: confirm Bedrock works and note tokens / latency / cost for PROGRESS.md
pip3 install --user -r scripts/requirements.txt        # in CloudShell: python3 / pip3
python3 scripts/bedrock_smoke_test.py path/to/lecture.pdf --page 1

# 1. build the website into web/dist, 2. package, 3. deploy (asks before applying)
bash scripts/build_web.sh
sam build
sam deploy

# 4. create an account, 5. run a small PDF through the deployed pipeline
python3 scripts/create_user.py --email you@example.com
python3 scripts/try_pipeline.py path/to/five-slides.pdf --email you@example.com
```

The stack outputs `WebsiteUrl` (open it in a browser), `ApiUrl`, `DataBucketName`,
`ProcessFunctionName` and `Region`. On Windows use `scripts\build_web.ps1` instead of the
`.sh` file. If `web/dist` is missing, the website shows a "frontend has not been built" page.

If Bedrock refuses the `us.` inference profile in the lab, deploy with the direct model:
`sam deploy --parameter-overrides BedrockModelId=amazon.nova-lite-v1:0 TextModelId=amazon.nova-lite-v1:0`.

## Watching cost and latency

- `GET /metrics` and `GET /metrics.csv` return one row per lecture: slides by method,
  tokens, model calls, inference time, total processing time, retries, estimated cost,
  mode, model and status (SPEC §13).
- The processing function logs one JSON line per slide and per job. In CloudWatch Logs
  Insights, on the log group `/aws/lambda/<stack>-process`:

  ```text
  fields @timestamp, lecture_id, processing_mode, slides, input_tokens, output_tokens,
         inference_ms, processing_ms, retries, estimated_cost_usd, status
  | filter event in ["lecture_completed", "lecture_failed"]
  | sort @timestamp desc
  ```

- The tutor: `GET /metrics` has a `tutor` array with one row per day (questions, tokens,
  retrieval and inference time, cost, retrieval mode), and `metrics.csv` carries the same
  rows as a second table. Each question also logs one JSON line on `/aws/lambda/<stack>-api`:

  ```text
  fields @timestamp, scope, retrieval_mode, retrieved_slides, retrieval_ms, inference_ms,
         input_tokens, output_tokens, estimated_cost_usd, supported, image_attached
  | filter event = "tutor_request"
  | sort @timestamp desc
  ```

Logs contain ids, counts and timings only: no slide text, model output, questions,
answers, file names, e-mail addresses or passwords.

## Cleaning up

```bash
aws s3 rm s3://<DataBucketName> --recursive     # the stack cannot delete a bucket that has files
sam delete
```

`sam deploy` also keeps a small "aws-sam-cli-managed-default" stack with a bucket for
deployment packages; delete it too when the project is over.

## Known limits and where to extend

- The S3 "database" suits a class-sized demo, not thousands of users (see the table above).
- The processing queue drains by itself only while the student's browser is open, beyond the
  first hand-over (see "Why the API matters" under "The processing queue"). The limit of two
  lectures at once is per user: there is still no cap across users.
- Showing a waiting lecture its place in line reads all of the user's lecture records (one
  list call plus one read per lecture). The frontend therefore refreshes the course list
  while something waits, instead of asking for every waiting row separately.
- Tutor and embeddings (P1): follow the pattern of `study/` (flashcards and quizzes): a
  generation function, a hook in `Processor._finalize` or a job message, the result stored
  under the lecture prefix, and routes mixed into `handlers/api.py`.
- Quizzes of a lecture are listed by reading every quiz document (fine for tens, not for
  thousands), and there is no endpoint to delete a single quiz: they go with the lecture.
- The daily quiz counters (`db/usage/quizzes/<date>/<user>.json`) are tiny and are not
  expired automatically; a lifecycle rule on `db/usage/` could do that.
- The study guide is one model call; a very long deck is summarised from trimmed slide
  notes (`GUIDE_INPUT_MAX_CHARS`), and a guide that hits the output limit says so at its end.
- Processing the same file again in the same mode is deduplicated. For repeated timing
  runs in the experiment, delete the earlier lecture first.
- Slide awareness is a set of heuristics (see "Slide awareness"). They were tested on
  generated PDFs, not yet on a wide range of real decks. `slide_kind` is logged for
  every slide so that wrong guesses can be found and the thresholds tuned.
- `sam build` creates a `.aws-sam/` folder at the repo root. It should be in `.gitignore`.

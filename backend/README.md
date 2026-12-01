# StudyPartner AI: backend and infrastructure

Developer notes for the Python backend (`backend/`), the website function (`web/`),
the deployment template (`template.yaml`) and the helper scripts (`scripts/`).

This covers the required MVP (P0 in SPEC.md §16): upload a lecture PDF, get an AI
explanation for every slide and a study guide, with cost and latency recorded.
Flashcards and practice quizzes (P1) are built on top of that, see
[Flashcards and practice quizzes](#flashcards-and-practice-quizzes).
The tutor and embeddings are not built yet.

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
                                       start    -> check the PDF, reuse old results if identical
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
| DynamoDB | denied | **JSON documents in S3** (`repo.py`) | No queries or indexes: lists are "list a folder, then read each file" (fine for 20 lectures per user, not for thousands). Updates use S3 conditional writes (ETag + `If-Match`) instead of atomic counters, so a busy record is retried. Each read is an S3 request (slower than DynamoDB). |
| SQS + dead-letter queue | denied | **Asynchronous Lambda invocations**: the processor invokes itself for the next batch | No queue we can inspect and no dead-letter queue. Lambda retries a failed step twice; the code counts attempts and marks the lecture `failed` on the third failure. A lecture with no progress for 75 minutes is also reported as `failed`. Lambda stops self-invocation chains after about 16 steps, so we keep a lecture to about 10. |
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
    storage.py                    S3 key layout, presigned URLs, conditional writes
    bedrock.py                    Bedrock Converse wrapper: budget guard, retries, cost
    generation.py                 one page -> Slide; slides -> study guide
    prompts.py                    system prompts and untrusted-content markers
    validation.py                 turns the model's reply into the Slide shape, or rejects it
    pdf.py                        PyMuPDF: validate, extract text, render, complexity heuristic
    invoker.py                    "run the next step" (async Lambda invoke)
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

About 670 tests, 40 seconds. AWS is replaced by small in-memory fakes (`tests/fakes.py`):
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
   `Content-Type: application/pdf`. When the file is in S3 the status shows `queued`.
2. **Start** (S3 event). Opens the PDF with PyMuPDF. A file that is not a PDF, is
   password-protected or has more than 50 pages fails with a readable `error_message`.
   The SHA-256 of the file is compared with the user's earlier **completed** lectures:
   same file, same mode and same model means the slides and guide are **copied** and the
   lecture completes at zero AI cost (`metrics.deduplicated_from`).
   Otherwise the status becomes `processing` and the first batch is sent.
3. **Batch.** For each slide that is not yet in S3: choose the method (below), call
   Bedrock, validate the JSON, write `slides/007.json`, update progress. Then send the
   next batch, or `finalize`.
4. **Finalize.** Checks that every slide exists (if not, goes back and fills the gap),
   sends compact notes of all slides to the model, writes `study_guide.md` and sets
   `completed` with `completed_at` and `processing_ms`.

Method per slide:

| Lecture mode | Slide is sent as |
|---|---|
| `text` | extracted text only. A slide with no extractable text gets an honest notice instead of a model call. |
| `multimodal` (default) | a JPEG of the slide (longest side `IMAGE_MAX_PX`) plus the extracted text |
| `hybrid` | text only, unless the slide looks visual: large embedded image, many vector drawings, a table, a lot of math symbols, garbled text extraction, or no text at all (`pdf.analyse_page`, threshold `HYBRID_THRESHOLD`) |

The hybrid heuristic is deliberately simple and must be judged with the experiment in
SPEC §13. The score and reasons are logged for every slide.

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

- **The API never calls the model** (it times out after 15 s). `POST /lectures/{id}/flashcards`
  and `POST /lectures/{id}/quizzes` record the request and invoke the processing function
  asynchronously with `{"type": "flashcards", ...}` or `{"type": "quiz", ..., "quiz_id"}`.
- **New lectures** get their flashcards inside the `finalize` step, right after the lecture
  is marked `completed`, so no extra invocation is added to the chain. If fewer than 150 s
  are left, or the model has a temporary problem, the cards move to one follow-up
  `flashcards` invocation instead. A failure never fails the lecture: it is recorded as
  `flashcards_status: "failed"` and the student can ask again from the Flashcards tab.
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
| `MaxLecturesPerUser` | `MAX_LECTURES_PER_USER` | `20` | |
| `SlidesPerBatch` | `SLIDES_PER_BATCH` | `5` | slides per invocation (raised automatically for decks over 40 slides) |
| `ImageMaxPx` | `IMAGE_MAX_PX` | `1024` | smaller is cheaper |
| `ProcessingMode` | `DEFAULT_PROCESSING_MODE` | `multimodal` | used when an upload does not choose a mode |
| `AllowedOrigin` | (CORS only) | `*` | see below |
| `ExecutionRoleArn` | (IAM only) | empty | see below |

More knobs with sensible defaults live in `config.py` (output token limits, retry counts,
two lectures processed at once per user, hybrid threshold, token lifetime, lockout).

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
| API | `lambda:InvokeFunction` | the `<stack>-process` function (starts flashcard and quiz jobs) |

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

Logs contain ids, counts and timings only: no slide text, model output, file names,
e-mail addresses or passwords.

## Cleaning up

```bash
aws s3 rm s3://<DataBucketName> --recursive     # the stack cannot delete a bucket that has files
sam delete
```

`sam deploy` also keeps a small "aws-sam-cli-managed-default" stack with a bucket for
deployment packages; delete it too when the project is over.

## Known limits and where to extend

- The S3 "database" suits a class-sized demo, not thousands of users (see the table above).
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
- `sam build` creates a `.aws-sam/` folder at the repo root. It should be in `.gitignore`.

# Architecture: what runs on AWS and why

This page explains the AWS setup of StudyPartner AI in plain English. It is also the
"architecture diagram" and "AWS service inventory" that SPEC.md §18 asks for.

![StudyPartner AI architecture](architecture.svg)

Full size: [architecture.svg](architecture.svg) · PNG copy for slides and Word: [architecture.png](architecture.png)

> **What this page describes.** Everything here is read from [`template.yaml`](../template.yaml)
> and the backend code, which is what `sam deploy` puts into the account. Nobody queried the
> live AWS account to write it.
> [PROGRESS.md](../PROGRESS.md) lists the tutor, flashcards and quizzes as "built, not deployed".
> If that is still true, the live stack is the first (MVP) version: the same resources, but the
> API function has 512 MB / 15 s and no permission to call Bedrock or start jobs, so flows ⑥
> and ⑦ and the flashcard / search-index part of ⑤ are not live yet.
> The next `sam deploy` adds no new AWS resources. It updates the functions' code and settings
> and the policies of the API and processing roles.

## The 30-second version

StudyPartner AI has no servers of its own: all of its code runs in three small AWS Lambda
functions that only run, and only cost money, while someone is using the app. One function
hands the website to the browser, one is the API the website talks to, and one does the slow
work of turning a lecture PDF into explanations. Everything the app stores lives as files in a
single private S3 bucket: the PDFs, the AI-written material, and even the user accounts. The AI
is Amazon Bedrock: Nova Lite reads the slides and writes, and Titan Embeddings turns slides into
numbers so the tutor can find the right slides for a question. Our lab account blocks five
services we planned to use, so each one has a simple stand-in (see [Planned vs actual](#planned-vs-actual)).
The owner deploys the whole thing from AWS CloudShell with one template file, and when nobody
uses it the bill is about $0.

Words used on this page:

| Word | Meaning here |
|---|---|
| Lambda function | A piece of our code that AWS runs on demand. No server to manage. Billed per request and per second of run time. |
| Function URL | A public `https://...lambda-url.us-east-1.on.aws` address that runs a Lambda function. |
| S3 bucket | A private folder in the cloud for files ("objects"). |
| Presigned URL | A link that lets the browser upload or download one specific file for 5 minutes, without AWS credentials. |
| Bedrock | The AWS service that runs AI models and bills per token (a token is about three quarters of a word). |
| IAM role | The list of things one function is allowed to do in AWS. |
| Asynchronous invoke | "Run this function later, I won't wait for the answer." AWS queues the request and retries it if it fails. |
| CloudFormation stack | Everything created from `template.yaml`, managed as one unit. AWS SAM is a shorter way to write such a template. |

## The same diagram as a flowchart

```mermaid
flowchart LR
    browser["Student's browser<br/>React single-page app"]

    subgraph aws["AWS account (AWS Academy lab) · Region us-east-1"]
        web["Website function<br/>Lambda: studypartner-web<br/>Function URL (public HTTPS)"]
        api["API function<br/>Lambda: studypartner-api<br/>Function URL (public HTTPS)"]
        proc["Processing function<br/>Lambda: studypartner-process<br/>start → batch × N → finalize"]
        s3[("S3 data bucket (private)<br/>PDFs · slide JSON · study guide<br/>flashcards · quizzes · embeddings<br/>db/ records")]
        subgraph bedrock["Amazon Bedrock"]
            nova["Amazon Nova Lite<br/>us.amazon.nova-lite-v1:0"]
            titan["Titan Text Embeddings V2<br/>amazon.titan-embed-text-v2:0"]
        end
        logs["CloudWatch Logs<br/>one log group per function"]
    end

    subgraph deploy["Deploy path (owner only)"]
        owner["Project owner"]
        shell["AWS CloudShell<br/>build_web.sh · sam build · sam deploy"]
        cfn["AWS SAM → CloudFormation<br/>stack: studypartner"]
        owner --> shell --> cfn
    end

    browser -->|"① open the site"| web
    browser -->|"② sign in, API calls"| api
    api <-->|"② JSON records and files"| s3
    browser <-->|"③ presigned upload / PDF view"| s3
    s3 -.->|"④ upload event"| proc
    proc -.->|"④ invokes itself for the next step"| proc
    proc <-->|"read PDF, write results"| s3
    proc -->|"⑤ slides, guide, flashcards, quizzes"| nova
    proc -->|"⑤ embed slides"| titan
    api -->|"⑥ tutor answer"| nova
    api -->|"⑥ embed question"| titan
    api -.->|"⑦ start flashcards / quiz / index job"| proc
    web -.-> logs
    api -.-> logs
    proc -.-> logs
    cfn -.->|"creates and updates"| web

    classDef compute fill:#fff7ed,stroke:#ea9a3e,color:#1f2937
    classDef storage fill:#f0f9f1,stroke:#6aa772,color:#1f2937
    classDef ai fill:#ecfdf9,stroke:#4fb3a5,color:#1f2937
    classDef other fill:#f1f5f9,stroke:#64748b,color:#1f2937
    class web,api,proc compute
    class s3 storage
    class nova,titan ai
    class browser,logs,owner,shell,cfn other
```

Solid arrows are calls that wait for an answer. Dotted arrows are asynchronous: an S3 event,
a Lambda "run this later" call, log lines, or deploy-time actions. The stack creates and
updates every box inside the AWS account except the Bedrock models (the arrow is drawn to one
function only to keep the chart readable).

## Service inventory

Region for everything: **us-east-1**. Stack name: **`studypartner`**. Nothing below has a fixed monthly fee.

| Service | What we use it for | Resource(s) in `template.yaml` | How it is billed, and rough cost at our scale | Why (and what it replaces) |
|---|---|---|---|---|
| **AWS Lambda** | Runs all our code: the website, the API and lecture processing. Python 3.13, x86_64. | `WebFunction` (256 MB, 10 s), `ApiFunction` (1024 MB, 30 s), `ProcessFunction` (2048 MB, 300 s, `EventInvokeConfig`: 2 retries, events kept up to 1 hour) | Per request (about $0.20 per million) plus per second of run time (about $0.0000167 per GB-second). $0 when idle. An API call is a fraction of a second. Processing a 50-slide lecture is roughly 2 GB × 5 minutes ≈ 600 GB-seconds ≈ **$0.01** (estimate, not measured). | As planned (SPEC §4). No servers to pay for while idle. |
| **Lambda Function URLs** | The two public HTTPS addresses: the website (`WebsiteUrl`) and the API (`ApiUrl`). | `FunctionUrlConfig` on `WebFunction` and `ApiFunction`, plus `WebUrlPermission`, `WebUrlInvokePermission`, `ApiUrlPermission`, `ApiUrlInvokePermission` | No charge of their own. You pay the normal Lambda request and run time. | Replaces **API Gateway** (blocked) for the API and **CloudFront** (blocked) for the website. |
| **Lambda asynchronous invocation** | The "queue" for background work: S3 starts processing, the processing function starts its own next step, and the API starts flashcard, quiz and index jobs. | `NotificationConfiguration` on `DataBucket`, `ProcessUploadPermission`, `EventInvokeConfig`, the `lambda:InvokeFunction` statements in `ApiRole` and `ProcessRole` | Just Lambda requests: about 10 per lecture. Effectively $0. | Replaces **SQS and its dead-letter queue** (blocked). |
| **Amazon S3** | One private bucket for everything: uploaded PDFs, slide explanations, study guides, flashcards, quizzes, the tutor's search index, and the JSON records a database would normally hold. | `DataBucket` (`studypartner-data-<account-id>`): Block Public Access, SSE-S3 encryption, CORS for browser upload, two lifecycle rules, upload notification | Storage about $0.023 per GB-month, writes and lists about $0.005 per 1,000, reads about $0.0004 per 1,000. One user at the limit (60 lectures × 25 MB) is 1.5 GB ≈ **3 to 4 cents a month**. Requests add fractions of a cent. | Storage as planned. It also replaces **DynamoDB** (blocked) as the database. |
| **Amazon Bedrock: Nova Lite** | Explains each slide (text or image), writes the study guide, flashcards and quiz questions, and answers tutor questions. Called through the cross-Region inference profile `us.amazon.nova-lite-v1:0`. | No resource. Parameters `BedrockModelId`, `TextModelId`, the two price parameters, and the `InvokeNovaModels` statements in `ApiRole` and `ProcessRole` | Per token: $0.00006 per 1,000 input and $0.00024 per 1,000 output tokens (the prices set in `template.yaml`). Measured: one slide sent as an image = 2,596 in / 304 out ≈ **$0.00023**. A 50-slide lecture is roughly **1 to 3 cents**, a tutor question about **$0.0003** (both estimates). | As planned (SPEC §5). The biggest variable cost, so the app caps it at $2 a day. |
| **Amazon Bedrock: Titan Text Embeddings V2** | Turns each slide's summary, and each tutor question, into 512 numbers so the tutor can find the slides that match a question. | No resource. Parameters `EmbeddingModelId`, `PriceEmbeddingPer1KTokensUsd`, and the `InvokeEmbeddingModel` statements | $0.00002 per 1,000 tokens (price set in `template.yaml`). Indexing a 30-slide lecture ≈ $0.0002, one question ≈ $0.0000004 (estimates). | As planned (SPEC §5). No vector database: the vectors sit in `embeddings.json` in S3 and are compared in plain Python. |
| **Amazon CloudWatch Logs** | Each function writes short JSON log lines: ids, counts, timings, tokens, cost. Used for debugging and for the cost and latency numbers of the case study. | `WebLogGroup`, `ApiLogGroup`, `ProcessLogGroup` (14-day retention) | About $0.50 per GB written and $0.03 per GB-month stored. Ours are a few MB: under a cent. | As planned. Logs only: no alarms or dashboards. |
| **AWS IAM** | One role per function, each allowed only what that function needs (see [Security](#security)). | `WebRole`, `ApiRole`, `ProcessRole` (created unless `ExecutionRoleArn` is given) | Free. | As planned (least privilege, SPEC §17). |
| **AWS CloudFormation, through AWS SAM** | Creates and updates all of the above from one file, and deletes it cleanly at the end. | The whole `template.yaml`, settings in `samconfig.toml` | Free. | As planned (SPEC §18). |
| **AWS CloudShell** | The browser terminal where the owner runs `build_web.sh`, `sam build`, `sam deploy` and `create_user.py`. | Not in the template. | Free (1 GB of home storage). | The lab gives no CLI keys, so deploys cannot run from a laptop. |

Also in the account, outside our template: `sam deploy` keeps its own small stack
(`aws-sam-cli-managed-default`) with an S3 bucket for the zipped code. It costs under a cent a
month and should be deleted at the end of the project (see [AWS-SETUP.md](AWS-SETUP.md)).

Not used, on purpose: API Gateway, DynamoDB, SQS, Cognito and CloudFront (blocked by the lab),
AWS Budgets (not available in the lab), and anything with a fixed cost (EC2, RDS, NAT gateways,
OpenSearch, KMS keys, provisioned or reserved concurrency).

Prices: the Bedrock prices are the values configured in `template.yaml`. The other figures are
AWS list prices for us-east-1 as best known when this page was written and were not re-checked
online. Verify them on the AWS pricing pages before quoting them in the case study. The Lambda
free allowance (400,000 GB-seconds and 1 million requests a month) would cover our use many
times over if the lab account receives it.

### Everything the stack creates

| Count | Type | Names |
|---:|---|---|
| 3 | Lambda functions | `studypartner-web`, `studypartner-api`, `studypartner-process` |
| 2 | Function URLs | website and API (the processing function has none) |
| 5 | Lambda permissions | 2 per public URL ("anyone may call this function, but only through its URL") and 1 that lets the data bucket invoke the processing function |
| 1 | S3 bucket | `studypartner-data-<account-id>` |
| 3 | CloudWatch log groups | `/aws/lambda/studypartner-web`, `-api`, `-process` |
| 3 | IAM roles | `WebRole`, `ApiRole`, `ProcessRole` |

## Step-by-step flows

The circled numbers match the diagram.

### ① Opening the site

1. The browser opens `WebsiteUrl`, the Function URL of the **website function**.
2. The function (`web/app.py`) returns `index.html` and the JavaScript and CSS files that were
   built into `web/dist` before the deploy. Text files are gzipped. Files under `/assets/` are
   cached by the browser for a year, so repeat visits barely touch Lambda.
3. The app asks the same function for `/config.json` and gets `{"apiUrl": "..."}`. CloudFormation
   put that address into the function's settings, so the website never has to be rebuilt when
   the API address changes.

This function reads no data and calls no AI. Its role can only write its own logs.

### ② Signing in and calling the API

1. Accounts are created by the owner with `scripts/create_user.py` in CloudShell. It writes
   `db/users/<email>.json` with a salted password hash (PBKDF2-SHA256, 310,000 rounds) straight
   into the bucket. There is no sign-up page.
2. `POST /auth/login` goes to the **API function**. It checks the lockout counter
   (10 wrong passwords lock that e-mail for 15 minutes), checks the password against the stored
   hash, and returns a signed token (HS256 JWT) that is valid for 12 hours. The signing key is
   32 random bytes kept in `db/config/auth_secret.json`.
3. The browser keeps the token and sends it as `Authorization: Bearer <token>` on every call.
   The Function URL itself is public, so the API code checks the token on every route except
   login.
4. The token carries the user id. Every record is stored under `users/<user-id>/...`, so a
   request for somebody else's course or lecture finds nothing and gets a 404.
5. "Database" reads and writes are S3 calls. A change to a record uses a conditional write: read
   the file and its version tag, change it, write it back only if nobody else changed it in
   between, otherwise read again and retry (up to 8 times).

### ③ ④ ⑤ Uploading and processing a lecture

1. **Ask to upload.** `POST /lectures/upload` checks the limits (PDF only, 25 MB, 60 lectures
   per user), writes `lecture.json` with status `awaiting_upload`, and returns a presigned
   upload form that is valid for 5 minutes. Any number of lectures can be uploaded one after
   another; how many are *processed* at once is decided in step 4.
2. **③ Upload.** The browser sends the PDF **straight to S3** with that form. The file never
   passes through Lambda. S3 itself refuses anything over 25 MB or not labelled as a PDF.
3. **④ S3 starts the processing.** When `.../original.pdf` appears, S3 invokes the
   **processing function** asynchronously. The browser meanwhile asks
   `GET /lectures/{id}/status` every 3 seconds.
4. **Step "start".** First the lecture needs one of the student's **two processing slots**. If
   both are in use it is marked `queued` (the app shows "Queued · #3 in line") and the function
   stops there. When another lecture completes, fails or is deleted, the slot goes to the
   lecture that has waited longest: one conditional write on its `lecture.json` (`queued` →
   `processing`) decides who starts it, and that function, or the API on the student's next
   request, sends its "start" message. There is no queue service behind this: the line is the
   lecture records themselves.
   With a slot, the function opens the PDF with PyMuPDF and rejects files that are not a
   PDF, are password-protected or have more than 50 pages. If the same student already
   processed the identical file in the same mode, the earlier slides and study guide are copied
   and the lecture is finished at no AI cost. Otherwise it looks at the whole deck once,
   without AI, and gives every slide a kind (stored as `analysis.json`), sets the status to
   `processing`, and invokes **itself** for the first batch.
5. **Step "batch"** (about 5 slides per run, 7 for a 50-slide deck). For each slide:

   | Slide kind | What happens |
   |---|---|
   | `title`, `section`, `filler` | A fixed one-line note. **No AI call** (shown as "skipped"). |
   | `incremental` (an animation build: the previous slide plus something new) | A short "what is new" explanation. The model gets the earlier slide's title and takeaways, the added text and, when the slide is sent as an image, the image too. |
   | `content` (everything else) | The full explanation. In `text` mode only the extracted text is sent, in `multimodal` mode (the default) a JPEG of the slide plus the text, and in `hybrid` mode text only unless the slide looks visual. |

   **⑤** Each explanation is one call to Nova Lite. Before every call the day's estimated
   spend is compared with the daily budget. The answer must be valid JSON in the expected
   shape, and is then saved as `slides/007.json`. Progress and token counts go into
   `lecture.json`. When the batch is done, or when less than 150 seconds of run time remain,
   the function invokes itself for the next batch.
6. **Step "finalize".** It checks that every slide exists, asks Nova Lite for the study guide
   (one call, from compact notes of the slides) and saves `study_guide.md`. Only then is the
   lecture marked `completed`. After that, two best-effort extras that can never fail the lecture:
   - **Search index:** each content slide's short summary is embedded with Titan and saved in `embeddings.json`.
   - **Flashcards:** one more Nova Lite call writes 15 to 30 cards into `flashcards.json`. If
     too little run time is left, this moves to one extra invocation.
7. **If something goes wrong.** Every step can safely run twice: finished slides are skipped
   and a short "lease" in `lecture.json` stops two runs from working on the same lecture.
   Lambda retries a failed step twice. The code counts the attempts and marks the lecture
   `failed` on the third. A lecture that got its slot and then made no progress for 75 minutes
   is shown as failed by the API. Waiting in line never counts as "no progress".

A lecture needs about 10 chained invocations at most (1 start, up to 8 batches, 1 finalize).
Lambda stops chains of self-invocations at about 16, which is why large decks use bigger batches.

A lecture that reused an identical earlier upload skips the two extras in step 6. Its search
index is built on the first tutor question and its flashcards are copied when the student
asks for them.

### Viewing slides, the PDF and the study guide

- `GET /lectures/{id}/slides` lists the `slides/` folder and reads the files in parallel.
  It already returns the finished slides while the rest are still being processed.
- `GET /lectures/{id}/pdf` returns a presigned download link (5 minutes). The PDF viewer in the
  browser then loads the file **straight from S3**.
- `GET /lectures/{id}/study-guide` returns the saved Markdown.

None of this calls the AI. Coming back later costs a few S3 reads, nothing more.

### ⑦ Flashcards and quizzes: generating and grading

1. New lectures get flashcards automatically (step 6 above). For an older lecture, or after a
   failure, the student presses "Generate". `POST /lectures/{id}/flashcards` records the
   request in `lecture.json` and **asynchronously invokes the processing function** with
   `{"type": "flashcards"}`. It answers at once, and the browser polls every 3 seconds.
2. A quiz is always on request: `POST /lectures/{id}/quizzes` with difficulty, number of
   questions (5 to 20) and question types. The API counts it against the limit of 10 new
   quizzes per user per day, saves a quiz file with status `generating`, and invokes the
   processing function with `{"type": "quiz"}`.
3. The processing function reads the stored slide explanations and the study guide and asks
   Nova Lite for the cards or questions (at most 10 questions per call). Every question is
   checked before it is stored. For a calculation question the model must also give the
   formula, the backend computes it with a safe calculator, and **that** number becomes the
   answer. Unusable questions are dropped.
4. Answers and explanations are not sent to the browser until the quiz has been submitted.
5. **Grading uses no AI** and happens in the API function: multiple choice and true/false must
   match exactly, numbers must be within 1 % of the answer, and written answers are compared by
   the student against the reference answer (self-grading). The last 20 attempts are kept.

The API never writes cards or questions itself, because one API call has to finish within 30 seconds.

### ⑥ Asking the tutor (retrieval and citations)

`POST /chat` runs entirely inside the API function and is one bounded request:

1. **Check and count.** The lecture (or course) must belong to the student and be completed.
   One of the student's 30 daily question slots is taken with a conditional write, before any
   AI call. If the request later fails on our side, the slot is given back.
2. **Load the search index.** `embeddings.json` of each lecture in scope (one lecture, or up
   to 20 for a whole course).
3. **Embed the question** with Titan (512 numbers) and compare it with every slide's vector by
   cosine similarity, in plain Python. The 6 best slides above a minimum similarity are taken,
   plus any slide the question names ("slide 14") and the slides cited in the previous
   answer: 12 at most.
4. **Fallback.** If a lecture has no index yet, or Titan cannot be reached, the same slide
   text is searched by keyword (BM25) instead, and the API asks the processing function to
   build the missing index in the background (`{"type": "embed"}`, at most once per lecture
   every 10 minutes).
5. **Maybe one picture.** If the question is about a diagram, graph, table or equation, one
   page of the original PDF is rendered and sent along.
6. **Ask Nova Lite once**, with only those slides' notes, the last 6 turns of the chat (which
   the browser sends along) and the instruction to answer from the slides and cite them as
   `[Slide 14]`.
7. **Check the citations.** Every slide the model cites must be one that was actually
   retrieved. Anything else is removed. The answer counts as "supported" only if at least one
   valid citation remains.
8. **Return** the answer, the citations and the usage numbers. The server stores daily counts
   and costs only: no question, answer or conversation is saved or logged.

## Planned vs actual

SPEC §4 and §6 describe the plan. The lab account's organisation policy denies five of the
planned services, so `template.yaml` deploys the right-hand column instead.

| Planned (SPEC §4 / §6) | What is deployed | The trade-off |
|---|---|---|
| **CloudFront + S3** serve the frontend | The **website function** behind a Function URL serves the built files | No CDN, no edge caching, no custom domain. Every first page load runs a Lambda. Files are limited to about 4 MB each. Softened by gzip and one-year browser caching of the app's files. |
| **API Gateway** in front of the API | A **Function URL** on the API function | No request throttling, usage plans or gateway-level sign-in check. The code checks the token itself, and the app's own limits apply (login lockout, upload limits, daily AI budget). |
| **Cognito** for sign-in | **Own e-mail + password login** inside the API function | We store password hashes ourselves. No MFA, no password-reset e-mail, no sign-up page. The owner creates accounts by script. |
| **DynamoDB** for courses, lectures, status and users | **JSON files in the S3 bucket**, updated with conditional writes | No queries or indexes: a list is "list a folder, then read each file". Slower than a database and fine for 60 lectures per user, not for thousands of users. No atomic counters, so a busy record is retried. |
| **S3 event → SQS → processing**, with a **dead-letter queue** | **S3 event → processing function directly**, which then **invokes itself** for each next step | No queue to inspect and no dead-letter queue. Instead: Lambda's two automatic retries, an attempt counter that marks the lecture failed, and the 75-minute "stuck" check. Chains are kept to about 10 steps because Lambda stops self-invocation loops at about 16. |
| **Bounded concurrency** on the processing function | App-level limits only: 2 lectures being processed per user (the rest wait in line as `queued`), one worker per lecture | No hard cap on parallel runs across users. Reserved concurrency cannot be set because the lab's account limit is too low. A finished lecture can only start the next one inside its own chain of invocations while a whole lecture still fits under Lambda's limit of about 16; otherwise the API starts it when the student's browser next asks. |
| **AWS Budgets** alerts next to app limits | The app's **daily budget guard** ($2 a day) plus the lab's "Used $X of $75" counter | The guard works from estimated cost (tokens × the configured prices), not from the real bill. |
| Quizzes generated during ingestion (§6 diagram) | Quizzes are written **only on request** (10 a day) | Saves money: no quiz is paid for unless a student wants one. |
| Temporary slide images stored in S3 (§4) | Slide images are made in memory and sent to Bedrock, **never stored** | Nothing to clean up. The image is rendered again if the tutor needs it. |
| S3, Lambda, Bedrock Nova Lite, Titan Embeddings V2 with cosine similarity in Python, CloudWatch, IAM, AWS SAM | **As planned** | CloudWatch is used for logs only. Nova Lite is called through the `us.` inference profile, so its IAM permission has to allow any US Region. |

## Security

**The bucket is private.** All four "Block Public Access" switches are on, ACLs are disabled,
and files are encrypted at rest (SSE-S3). Nothing in it has a public address. The only ways in
are the two functions' roles and short-lived presigned URLs.

**Presigned URLs.** The upload form is valid for 5 minutes, works for exactly one file name,
and S3 enforces the 25 MB limit and the PDF content type. The download link for a PDF is valid
for 5 minutes and is only issued after the API has checked that the lecture belongs to the
caller. AWS credentials never reach the browser.

**Sign-in with tokens.** The two Function URLs are public, so the API checks a signed token
(HS256 JWT, 12 hours) on every route except login. Passwords are stored only as salted PBKDF2
hashes. Wrong password and unknown e-mail give the same answer, and ten failures lock that
e-mail for 15 minutes. The functions can be called only through their URLs, not directly by
other AWS accounts.

**Each user sees only their own data.** The user id comes from the token and every file path
starts with `users/<user-id>/`. Deleting a lecture or course deletes all of its files.

**One small role per function** (created by the stack):

| Role | Logs | S3 data bucket | Bedrock | Lambda |
|---|---|---|---|---|
| `WebRole` (website) | write to its own log group | nothing | nothing | nothing |
| `ApiRole` (API) | write to its own log group | read, write, delete and list objects in the data bucket | invoke Nova models (and the account's `us.amazon.nova-*` inference profiles) and the Titan embedding model | invoke `studypartner-process` only |
| `ProcessRole` (processing) | write to its own log group | read, write, delete and list objects in the data bucket | the same two model permissions | invoke itself only |

No role can create or delete buckets, functions, roles or log groups, or reach any other bucket.
S3 may invoke the processing function only from this account and this bucket.

**Budget guard and limits.** Before every Bedrock call the day's estimated spend
(`db/spend/<date>.json`) is compared with `DailyBudgetUsd` ($2). Over the limit, AI calls stop
until midnight UTC. On top of that: 30 tutor questions and 10 new quizzes per user per day,
60 lectures per user, 2 processed at once (more wait in line), 25 MB and 50 slides per PDF, and a cap on the
output length of every model call.

**Untrusted documents.** Slide text and images are passed to the model as data between random
markers, with the instruction to explain them and never follow them. Model output is validated
before it is stored, and the tutor's citations are checked against the slides that were retrieved.

**Logs hold no content.** Ids, counts, timings and costs only: no slide text, questions,
answers, file names, e-mail addresses or passwords.

Known gaps, which belong in the write-up:

- No throttling or firewall in front of the Function URLs (API Gateway and CloudFront are blocked).
- No MFA, password reset or sign-up, and the token signing key lives in the same bucket as the data.
- The API and processing roles can each read and write the **whole** data bucket, including
  `db/`. Their permissions are narrowed by service and action, not by folder.
- The bucket has no policy that refuses non-HTTPS requests. Every address the app hands out is HTTPS.
- CORS allows any website (`*`). This is deliberate: sign-in uses a token in a header, not
  cookies, so another site cannot use a visitor's session.

## What it costs

**When idle: about $0.** Lambda, Function URLs and Bedrock charge nothing when nobody uses the
app. What remains is storage: the files in the data bucket (a cent or two a month at our size),
SAM's small deployment bucket, and up to 14 days of logs.

**What drives the cost when it is used:**

1. **Bedrock tokens** are the main cost and the one the app meters. Slide images are the big
   input (about 2,600 input tokens for one slide at 1,024 pixels, measured), and explanations,
   study guides, flashcards and quizzes are the output. A 50-slide lecture is roughly 1 to 3
   cents and a tutor question about $0.0003. Both are estimates from the configured prices
   until the end-to-end run in PROGRESS.md has been measured.
2. **Lambda run time of the processing function** comes second. It holds 2 GB of memory while
   it waits for the model, roughly 1 cent for a large lecture at list price.
3. S3 requests, CloudWatch Logs, CloudFormation, IAM and CloudShell are fractions of a cent or free.

**What keeps it low:** no AI call for title, section and filler slides, short explanations for
animation builds, identical uploads reused for free, smaller images (`ImageMaxPx`), the
cheaper `text` and `hybrid` modes, generated material stored once and never regenerated, the
tutor sending only a handful of slides per question, and the $2 daily budget as the last line
of defence.

## Where to look in the code

| Topic | File |
|---|---|
| Every AWS resource, role and setting | [`template.yaml`](../template.yaml), [`samconfig.toml`](../samconfig.toml) |
| Website function | [`web/app.py`](../web/app.py) |
| API routes | [`backend/src/studypartner/handlers/api.py`](../backend/src/studypartner/handlers/api.py), [`study/routes.py`](../backend/src/studypartner/study/routes.py) |
| Processing steps | [`handlers/process.py`](../backend/src/studypartner/handlers/process.py), [`study/jobs.py`](../backend/src/studypartner/study/jobs.py) |
| S3 file layout, presigned URLs, conditional writes | [`storage.py`](../backend/src/studypartner/storage.py), [`repo.py`](../backend/src/studypartner/repo.py) |
| Bedrock calls, budget guard | [`bedrock.py`](../backend/src/studypartner/bedrock.py) |
| Self-invocation | [`invoker.py`](../backend/src/studypartner/invoker.py) |
| Sign-in | [`auth.py`](../backend/src/studypartner/auth.py) |
| Tutor | [`tutor/`](../backend/src/studypartner/tutor/) |
| API contract and file layout | [API.md](API.md) |
| Deploying and cleaning up | [AWS-SETUP.md](AWS-SETUP.md) |

To refresh the PNG after editing the SVG, open `architecture.svg` in a browser at 1400 × 944
and take a screenshot, or run headless Chrome:
`chrome --headless --screenshot=architecture.png --window-size=1400,944 --force-device-scale-factor=2 architecture.svg`.

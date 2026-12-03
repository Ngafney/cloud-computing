# Progress tracker

Check this file before starting work, and update it in your pull request.
Status values: `todo` · `in progress (name)` · `built, not deployed` · `live, not verified` · `done`

*Last updated: 2026-12-01. Tests: 1,016 backend (pytest) + 231 frontend (vitest), all passing.*

## Setup (SPEC.md §20)
| Task | Status | Notes |
|---|---|---|
| Verify AWS account permissions | done | Lab blocks API Gateway, DynamoDB, SQS, Cognito, CloudFront (see docs/AWS-SETUP.md) |
| Confirm Bedrock access | done | Nova Lite `us.amazon.nova-lite-v1:0` and Titan Embeddings V2 both work from CloudShell |
| Budget alert | n/a | Lab has no Budgets; watch "Used $X of $75" + the app's $2/day AI limit |
| Single-slide multimodal inference test | done | 2026-11-30, Nova Lite, multimodal, title slide (1024 px JPEG): **2,596 in / 304 out tokens, 2,620 ms, ≈$0.00023** |
| First deploy | done | 2026-12-01, stack `studypartner` in us-east-1 |
| End-to-end pipeline measured | todo | Run `scripts/try_pipeline.py` on a 5-slide PDF and record its cost and time here |

## P0: required MVP
| Task | Status | Notes |
|---|---|---|
| Course dashboard | done | used on the live site |
| PDF upload (presigned S3 URL) | done | |
| Async slide processing (S3 → Lambda, self-chaining batches) | done | SQS blocked, see backend/README.md |
| Multimodal Bedrock inference | done | text / multimodal / hybrid modes |
| Slide-by-slide explanations | done | 47-slide "Serverless" deck processed |
| Comprehensive study guide | done | |
| Original PDF viewer | done | |
| Persistent generated content | done | + duplicate-upload reuse |
| Basic access protection | done | own login (Cognito blocked) |
| Cost and latency logging | done | Settings → metrics table + CSV |

## Improvements from user testing
| Task | Status | Notes |
|---|---|---|
| Simpler navigation (lecture-centric: Slides / Study guide / Flashcards / Quiz / Ask tutor on one lecture page) | built, not deployed | ND logo + navy accent; screenshots in docs/screenshots/ |
| Skip title / section / filler slides (no AI call) | built, not deployed | merged in PR #5 |
| Animation builds: explain only what's new | built, not deployed | compares text + a tiny image of each slide (PR #5) |
| Shorter, proportional explanations | built, not deployed | PR #5. Only new uploads use the new prompts |
| False "Part of this slide was hard to read" warning | built, not deployed | PR #7. Also fixes already-processed slides |
| Upload many lectures at once: they queue up instead of failing | built, not deployed | Branch `feat/processing-queue`. Two are processed at a time, the rest show "Queued · #3 in line" and start by themselves. One upload window for a whole pile of PDFs. Limit raised to 60 lectures per user. Not yet tried on AWS: see backend/README.md, "The processing queue" |
| Rename the site to "Notebook XL" (logo: "Notebook" + bold "XL", tab titles, welcome text) | built, not deployed | Branch `rename-to-notebook-xl`. The AI prompts and backend messages still say "StudyPartner" |
| Ask for flashcards / quizzes before the lecture is ready | built, not deployed | Same branch. They wait ("queued") and start when processing finishes; several quizzes can be requested in a row |
| Lectures in alphabetical order, and "Rename" | built, not deployed | Same branch. "CH 2" before "CH 10"; rename from the ⋯ menu on a lecture row or the lecture page (`PATCH /lectures/{id}`) |

## P1: if time allows
| Task | Status | Notes |
|---|---|---|
| Interactive flashcards | built, not deployed | Made after the study guide; older lectures get a "Generate flashcards" button |
| Practice quizzes | built, not deployed | Max 10 new quizzes per user per day; numeric answers re-computed in Python; written answers self-graded |
| Lecture-specific AI tutor | built, not deployed | `POST /chat`, 30 questions/day, citations checked (docs/API.md) |
| Course-wide AI tutor | built, not deployed | searches every completed lecture of the course |
| Semantic retrieval | built, not deployed | Titan Embeddings V2 + cosine in Python, keyword fallback. Similarity threshold needs tuning on real lectures |
| Hybrid processing | built, not deployed | heuristic needs the §13 experiment |
| Processing performance comparison (§13 experiment) | todo | Needs the 3 test PDFs (see TODO.md). Run each in text / multimodal / hybrid, export the CSV, score quality by hand |
| Study material export | todo | e.g. download the study guide as Markdown/PDF and the flashcards as CSV |
| Tutor usage table on the Settings page | todo | numbers already in `GET /metrics` and the CSV |

## Case-study deliverables (SPEC.md §18)
| Deliverable | Status | Notes |
|---|---|---|
| Source code + reproducible deploy (SAM) | done | this repo, `template.yaml`, `docs/AWS-SETUP.md` |
| README with setup and deploy instructions | done | `docs/AWS-SETUP.md`, `backend/README.md`, `frontend/README.md` |
| Environment variable template | done | `.env.example`, `frontend/.env.example` |
| Cleanup instructions | done | end of `docs/AWS-SETUP.md` |
| Architecture diagram of the deployed system | done | docs/architecture.svg / .png + docs/ARCHITECTURE.md |
| AWS service inventory | done | table in docs/ARCHITECTURE.md |
| Cost and latency measurements | todo | from the metrics CSV after real use |
| Processing-mode comparison results (§13) | todo | |
| Scaling to 10,000 users estimate (§14) | todo | based on measured costs |
| Known limitations and future work | todo | start from "known gaps" in docs/ARCHITECTURE.md (e.g. functions can read the whole bucket incl. `db/`) |
| List of AI coding tools used | todo | Claude Code (Opus 5.5, with Fable 5.2 subagents); add Codex if teammates use it |

## AWS spend log
| Date | Lab "Used" counter | Notes |
|---|---:|---|
| 2026-11-30 | $20.70 of $75 | before this project started (earlier labs) |

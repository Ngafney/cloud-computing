# Progress tracker

Check this file before starting work, and update it in your pull request.
Status values: `todo` · `in progress (name)` · `done`

## Setup (SPEC.md §20): do this first
| Task | Status | Notes |
|---|---|---|
| Verify AWS account permissions | done | Lab blocks API Gateway, DynamoDB, SQS, Cognito, CloudFront (see docs/AWS-SETUP.md) |
| Confirm Bedrock access to Nova Lite | done | `us.amazon.nova-lite-v1:0` works from CloudShell |
| Budget alert | n/a | Lab has no Budgets; watch "Used $X of $75" + app's $2/day limit |
| Single-slide multimodal inference test (tokens + latency) | done | 2026-11-30, Nova Lite, multimodal, title slide (1024 px JPEG): **2,596 in / 304 out tokens, 2,620 ms, ≈$0.00023** |
| Minimal end-to-end pipeline for a 5-slide PDF | todo | Owner: deploy, then `scripts/try_pipeline.py` |

## P0: required MVP
Code for all P0 items is written and tested offline (299 backend + 64 frontend tests). Each row becomes "done" only after it is verified on the deployed app.
| Task | Status | Notes |
|---|---|---|
| Course dashboard | built, not deployed | |
| PDF upload (presigned S3 URL) | built, not deployed | |
| Async slide processing (S3 → Lambda, self-chaining batches) | built, not deployed | SQS blocked, see backend/README.md |
| Multimodal Bedrock inference | built, not deployed | text / multimodal / hybrid modes |
| Slide-by-slide explanations | built, not deployed | |
| Comprehensive study guide | built, not deployed | |
| Original PDF viewer | built, not deployed | |
| Persistent generated content | built, not deployed | + duplicate-upload reuse |
| Basic access protection | built, not deployed | own login (Cognito blocked) |
| Cost and latency logging | built, not deployed | Settings → metrics table + CSV |

## P1: if time allows
| Task | Status | Notes |
|---|---|---|
| Interactive flashcards | built, not deployed | Made after the study guide; older lectures: "Generate flashcards" button. Needs a redeploy (template.yaml changed) |
| Practice quizzes | built, not deployed | Max 10 new quizzes per user per day; numeric answers are re-computed, written answers are self-graded |
| Lecture-specific AI tutor | built, not deployed | `POST /chat`, 30 questions/day, citations checked (docs/API.md) |
| Course-wide AI tutor | built, not deployed | searches every completed lecture of the course |
| Semantic retrieval | built, not deployed | Titan Embeddings V2 (works in the lab) + cosine in Python, keyword fallback. The similarity threshold still needs tuning on real lectures |
| Hybrid processing | built, not deployed | heuristic needs the §13 experiment |
| Processing performance comparison | todo | |
| Study material export | todo | |

## AWS spend log
| Date | Amount so far | Notes |
|---|---:|---|
| | $0.00 | |

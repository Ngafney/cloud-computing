# StudyPartner AI

An AI study platform that turns university lecture slides into explanations, study guides, flashcards, quizzes, and an AI tutor. It runs on serverless AWS (Bedrock, Lambda, S3, and related services).

| File | What it's for |
|---|---|
| [SPEC.md](SPEC.md) | **The full plan.** What we're building and how. This is the source of truth. |
| [TODO.md](TODO.md) | **Setup and to-dos for people:** accounts, AWS, and team decisions. |
| [PROGRESS.md](PROGRESS.md) | Who's working on what, and what's done. |
| [HOW-TO-MAKE-CHANGES.md](HOW-TO-MAKE-CHANGES.md) | **New here? Start with this.** How to make changes with Claude or Codex. No coding needed. |
| [AGENTS.md](AGENTS.md) | Rules that Claude and Codex follow when they work on the code. |

## Status

**Live on AWS** (AWS Academy lab, us-east-1). Built: courses, PDF upload and processing, slide-by-slide viewer, study guide, flashcards, practice quizzes and an AI tutor.

- **How it's built on AWS:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (diagram + plain-English explanation)
- **Deploying / updating:** [docs/AWS-SETUP.md](docs/AWS-SETUP.md)
- **API between website and backend:** [docs/API.md](docs/API.md)

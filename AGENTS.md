# Rules for AI coding agents (Claude, Codex, and others)

Claude reads this file through `CLAUDE.md`, and Codex reads it directly. **Both tools follow the same rules.** If you change a rule, change it here.

## What we're building
**StudyPartner AI.** The full plan is in [SPEC.md](SPEC.md), and it is the source of truth. Read it before starting any task.
- Follow the priorities in SPEC.md §16 (P0 before P1 before P2) and the starting steps in §20.
- If a request conflicts with SPEC.md, say so and ask before going ahead.
- Don't change SPEC.md unless the task is specifically to change the plan.

## Who you're working with
Four people work on this project, and some of them are **not technical**. They describe what they want in plain English.
- Explain what you changed in simple words, with no jargon. Briefly say why when it matters.
- If a request is unclear, very large, or could break something, ask a short question first, or suggest splitting it into smaller steps.

## How changes are made (Git)
- **Never commit or push to `main` directly.** Always work on a new branch with a short name (for example `add-course-dashboard`).
- Keep each branch to one change or feature, and keep pull requests small so they're easy to review.
- When you finish, open a pull request with:
  - a plain-English title
  - a description covering what changed, why, how to test it, and anything that still needs to be done
- Before you start, check [PROGRESS.md](PROGRESS.md) so you don't duplicate someone else's work. Update it in your pull request when you finish or start a piece of work.
- Don't delete files or rewrite large parts of the project without asking first.

## AWS and money: read this carefully
- The project runs on **one AWS account, owned by the repo owner**, with a **$20 total budget** (aim for under $10).
- **Never create, change, or delete AWS resources yourself, and never run deploy commands** (`sam deploy`, `aws ...` commands that change things, and so on). Write the code and the deployment config (AWS SAM), and the owner deploys it.
- **Never put secrets in the repo:** no AWS keys, passwords, or tokens. Use environment variables and add the variable *names* to `.env.example`.
- Anything with an ongoing fixed cost needs the owner's approval first, even a small one (EC2, RDS, OpenSearch, NAT gateways, provisioned capacity, and so on). See SPEC.md §4 and §11.
- Always keep usage limits, bounded concurrency, and token limits in place (SPEC.md §11). Never remove them to make something "work."
- Keep Bedrock model IDs, the region, and limits in configuration, not hardcoded.

## Code conventions
- Frontend: React + TypeScript + Vite + Tailwind in `frontend/`.
- Backend: Python Lambda functions in `backend/`.
- Infrastructure: an AWS SAM template in `infra/` (or at the repo root, as `template.yaml`).
- Add tests for the logic you write where it's practical. Don't fake AI responses in the real app; mocks are fine in tests only.
- Treat uploaded PDFs as untrusted input (SPEC.md §10 and §17).
- Don't log raw student documents or full conversations (SPEC.md §13).

_The exact folder layout and the commands to run, test, and deploy will be added here once the project is set up._

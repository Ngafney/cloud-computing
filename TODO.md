# To-do list

These are the **people tasks**: setup, testing and decisions only humans can do. The status of each feature is in [PROGRESS.md](PROGRESS.md).
To tick a box, edit this file on GitHub and change `[ ]` to `[x]`.

*Last updated: 2026-12-01*

## Owner (repo + AWS account)

### Right now
- [ ] **Redeploy** to put the latest merges live: flashcards, quiz, AI tutor, shorter slide explanations, and the false "hard to read" fix. See "Updating" in [docs/AWS-SETUP.md](docs/AWS-SETUP.md).
- [ ] **Test the new features on the live site:**
  - [ ] Upload a deck that has section slides and animation builds. Check that filler slides get a small card, that builds say "Builds on slide N", and that explanations are shorter.
  - [ ] Flashcards: automatic for new lectures, plus the "Generate flashcards" button on an older lecture.
  - [ ] A 5-question practice quiz: submit it and check the results.
  - [ ] Ask the AI tutor a few questions, one about a single lecture and one about the whole course. Check that the slide links work.
- [ ] Note anything that looks wrong (a screenshot is best) and send it to Claude or Codex to fix.

### Team access
- [ ] jpometti-droid: accept the GitHub invite (it was still pending on 2026-11-30)
- [ ] If Codex still says "no access" for a teammate, install the Codex/ChatGPT GitHub app on **your** account with access to `cloud-computing`
- [ ] Create a website login for each teammate (`python3 scripts/create_user.py --email ...` in CloudShell) and send each their password privately
- [ ] Decide whether the repo goes back to **private** (it's public for now)

### AWS setup ([docs/AWS-SETUP.md](docs/AWS-SETUP.md), everything runs in CloudShell)
- [x] Region `us-east-1`; Nova Lite and Titan Embeddings V2 work in Bedrock
- [x] Checked which services the lab allows (no Budgets, Cognito, DynamoDB, SQS, API Gateway or CloudFront)
- [x] Single-slide AI test (results in PROGRESS.md)
- [x] First deploy, website working, owner login created
- [ ] Run `python3 scripts/try_pipeline.py` on a 5-slide PDF and copy its cost and time into PROGRESS.md

### Ongoing
- [ ] Merge pull requests (or check teammates' merges)
- [ ] Redeploy after merges
- [ ] Each week, log the lab's "Used $X of $75" in PROGRESS.md
- [ ] **When the project is finished:** shut everything down (end of docs/AWS-SETUP.md)

## Every teammate
- [ ] Accept the GitHub invite (check your email or https://github.com/notifications)
- [ ] **Verify your GitHub email** (Settings → Emails). New accounts can't access shared repos properly until this is done.
- [ ] Open https://github.com/Ngafney/cloud-computing while signed in, and make sure you can see it
- [ ] Connect Claude (claude.ai/code) **or** Codex to GitHub (see [HOW-TO-MAKE-CHANGES.md](HOW-TO-MAKE-CHANGES.md))
- [ ] Sign in to the website with the login the owner sends you, and try uploading a lecture
- [ ] Skim [SPEC.md](SPEC.md) §1 (overview) and §16 (priorities)
- [ ] Put your name next to one task in [PROGRESS.md](PROGRESS.md) before you start it

## Team decisions to make
- [ ] Who owns which area (e.g. AI prompts and quality, the §13 experiment, the case-study write-up, the demo)
- [ ] Pick 3 test lecture PDFs **we're allowed to use**, each **50 pages or fewer**: a text-heavy business lecture, a math lecture with equations, and a technical lecture with diagrams (SPEC.md §13)
- [ ] Demo date, and who presents
- [ ] Who writes the case study (costs, latency, experiment results, scaling estimate)

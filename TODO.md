# To-do list

These are the **people tasks**: the setup and decisions only humans can do. The features being built are tracked in [PROGRESS.md](PROGRESS.md).
To tick a box, edit this file on GitHub and change `[ ]` to `[x]`.

## Owner (repo + AWS account)

### Team access
- [ ] Make sure every teammate has accepted their GitHub invite (**Settings → Collaborators** on the repo)
- [ ] Install the **Claude** GitHub app on your account, with access to `cloud-computing`, so the Claude users can see the repo
- [ ] Install the **Codex/ChatGPT** GitHub app on your account, with access to `cloud-computing`, so the Codex users can see the repo
- [ ] Decide whether the repo goes back to **private** once everyone has access (it's public for now)

### AWS setup: follow [docs/AWS-SETUP.md](docs/AWS-SETUP.md) (everything runs in CloudShell)
- [x] Region `us-east-1`; Nova Lite works in Bedrock
- [x] Checked which services the lab allows (no budgets, Cognito, DynamoDB, SQS, API Gateway or CloudFront)
- [ ] Single-slide AI test (Step 1); record the tokens, latency and cost in PROGRESS.md
- [ ] Deploy (Step 2) and save the `WebsiteUrl`
- [ ] Create a login for each teammate (Step 3) and send each their password privately
- [ ] Test the pipeline with a 5-slide PDF (Step 4), then in the website

### Ongoing
- [ ] Merge pull requests (or check teammates' merges)
- [ ] Redeploy after merges (see "Updating" in docs/AWS-SETUP.md)
- [ ] Log the lab's "Used $X of $75" in PROGRESS.md each week
- [ ] **When the project is finished:** shut everything down (end of docs/AWS-SETUP.md)

## Every teammate
- [ ] Accept the GitHub invite (check your email or https://github.com/notifications)
- [ ] **Verify your GitHub email** (Settings → Emails). New accounts can't access shared repos properly until this is done.
- [ ] Open https://github.com/Ngafney/cloud-computing while signed in, and make sure you can see it
- [ ] Connect Claude (claude.ai/code) **or** Codex to GitHub (see [HOW-TO-MAKE-CHANGES.md](HOW-TO-MAKE-CHANGES.md))
- [ ] Skim [SPEC.md](SPEC.md) §1 (overview) and §16 (priorities)
- [ ] Put your name next to one task in [PROGRESS.md](PROGRESS.md) before you start it

## Team decisions to make
- [ ] Who owns which area (e.g. frontend / backend / AI prompts / testing and the experiment)
- [ ] Find 3 test lecture PDFs **we're allowed to use**: a text-heavy business lecture, a math lecture with equations, and a technical lecture with diagrams (SPEC.md §13)
- [ ] Demo date, and who presents
- [ ] Who writes the case-study write-up (costs, latency, experiment results)

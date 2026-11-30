# To-do list

These are the **people tasks**: the setup and decisions only humans can do. The features being built are tracked in [PROGRESS.md](PROGRESS.md).
To tick a box, edit this file on GitHub and change `[ ]` to `[x]`.

## Owner (repo + AWS account)

### Team access
- [ ] Make sure every teammate has accepted their GitHub invite (**Settings → Collaborators** on the repo)
- [ ] Install the **Claude** GitHub app on your account, with access to `cloud-computing`, so the Claude users can see the repo
- [ ] Install the **Codex/ChatGPT** GitHub app on your account, with access to `cloud-computing`, so the Codex users can see the repo
- [ ] Decide whether the repo goes back to **private** once everyone has access (it's public for now)

### AWS setup (SPEC.md §20): needed before any building
- [ ] Choose an AWS region that has Bedrock with Nova Lite and Titan Embeddings V2 (e.g. `us-east-1`)
- [ ] Turn on Bedrock model access for **Amazon Nova Lite** and **Titan Text Embeddings V2**
- [ ] Create an **AWS Budget** with email alerts at $5, $10 and $15
- [ ] Check whether Cognito is allowed on the account (SPEC.md §17)
- [ ] Install the AWS CLI and AWS SAM CLI on your computer (needed to deploy)
- [ ] Run the first single-slide test with Claude's help, and record the tokens, latency and cost in PROGRESS.md

### Ongoing
- [ ] Review and merge pull requests
- [ ] Deploy after merges that change the backend or infrastructure
- [ ] Log AWS spending weekly in PROGRESS.md
- [ ] **When the project is finished:** delete all AWS resources (see the cleanup instructions, to be written)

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

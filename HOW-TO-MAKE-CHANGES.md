# How to make changes (no coding needed)

We're building **StudyPartner AI**. The full plan is in [SPEC.md](SPEC.md). You don't need to read all of it, because the AI reads it for you. It's worth skimming §1 (overview) and §16 (priorities).

You can use **Claude** or **Codex**. They follow the same rules, which are in [AGENTS.md](AGENTS.md).

## One-time setup

**Everyone:** accept the GitHub invite to the `cloud-computing` repo. Check your email and click **Accept**. If you don't have a GitHub account, create a free one first.

**If you use Claude:**
1. Sign in at [claude.ai](https://claude.ai) with a plan that includes Claude Code.
2. Go to [claude.ai/code](https://claude.ai/code), connect your GitHub account, and give it access to `cloud-computing`.

**If you use Codex:**
1. Sign in to ChatGPT with a plan that includes Codex, then open Codex in your browser.
2. Connect your GitHub account and give it access to `cloud-computing`.
3. When it asks you to set up an environment for the repo, the default settings are fine for now.

## Every time you want to change something
1. **Check [PROGRESS.md](PROGRESS.md)** to see what's done and what other people are working on. Pick something nobody else is doing.
2. Start a new session or task on the `cloud-computing` repo.
3. **Describe what you want in plain English.** For example:
   - *"Build the course dashboard from SPEC.md section 2.1."*
   - *"Make the flashcard buttons bigger on mobile."*
   - *"Explain how the upload feature works."*
4. Answer any questions the AI asks. Reply the way you'd talk to a person.
5. When it's done, make sure it **opens a pull request**. A pull request is a proposal: "here's my change, please approve it." If it hasn't opened one, ask it to.
6. Open the pull request on GitHub, look over the description, and click **Merge pull request**. No approval is needed, so you can merge your own changes. If you're unsure about a change, ask a teammate to look at it first.

## About AWS (the cloud account)
- The app runs on the **owner's AWS account**, and we have a **$20 total budget**.
- **Only the owner deploys** (puts the app on AWS). Your job is to get the code written. The AI won't touch AWS directly.
- Never paste AWS passwords or keys into Claude, Codex, or GitHub. If the AI says it needs one, tell the owner instead.

## Tips
- **One change per session.** Small requests work much better than huge ones.
- **Be specific.** "Make the title bigger and dark blue" works better than "make it look nicer."
- **Avoid collisions.** If two people change the same feature at the same time, their changes can conflict. Use PROGRESS.md to call dibs.
- **Mistakes can be undone.** Every merged pull request has a **Revert** button on GitHub that undoes it.
- **Stuck?** Ask the AI: *"Explain what you did in simple terms"* or *"Undo that."*

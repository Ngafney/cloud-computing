# AWS setup and deployment (owner only)

Our account is a **course lab** in AWS Academy / Vocareum. It doesn't give out CLI keys, so **everything runs in AWS CloudShell**, a terminal inside the AWS website that is already logged in.

> **Region:** always **US East (N. Virginia) `us-east-1`**.
> **Money:** watch **"Used $X of $75"** on the lab page. Our target is under $20 for the whole project. The app also stops AI calls at **$2/day** (`DailyBudgetUsd` in `template.yaml`).

## What the lab allows (checked 2026-11-30)
| Service | Allowed? | What we use instead |
|---|---|---|
| S3, Lambda, CloudFormation, IAM roles, Bedrock (Nova Lite) | ✅ | n/a |
| API Gateway | ❌ | Lambda **Function URL** |
| DynamoDB | ❌ | Small JSON files in S3 |
| SQS | ❌ | The processing Lambda calls itself |
| Cognito | ❌ | The app's own email + password login |
| CloudFront | ❌ | A small Lambda serves the website |

---

## Every session: open CloudShell
1. On the lab page, click **Start Lab** and wait for the green dot. Then click **AWS ●** to open the console.
2. Check that the region menu (top-right) says **N. Virginia**.
3. Click the **`>_`** icon in the top bar to open CloudShell.

CloudShell keeps your home folder (`~`) between sessions, so the code stays downloaded.

## First time only: get the code
```bash
git clone https://github.com/Ngafney/cloud-computing.git
cd cloud-computing
python3 -m venv ~/sp-venv && source ~/sp-venv/bin/activate && pip install -r scripts/requirements.txt
```
(`pip3 install --user` fails in CloudShell. The project's own environment, `~/sp-venv`, also keeps these packages away from the SAM tool.)

**At the start of every later session**, turn the environment back on and get the latest code:
```bash
source ~/sp-venv/bin/activate && cd ~/cloud-computing && git pull
```
Your prompt starts with `(sp-venv)` when it's on.

## Step 1: Test the AI on one slide (about $0.001)
1. Upload a lecture PDF to CloudShell: **Actions → Upload file** (top-right of CloudShell). It lands in `~`.
2. Run:
```bash
python3 scripts/bedrock_smoke_test.py ~/YOUR-FILE.pdf --page 1
```
3. Copy the printed tokens, latency and cost into [PROGRESS.md](../PROGRESS.md).

## Step 2: Deploy
```bash
bash scripts/build_web.sh
sam build
sam deploy
```
- `build_web.sh` builds the website. If it says **Node is too old**, run the install line it prints, then run it again.
- **"No space left on device":** CloudShell only has 1 GB. Free space with the command below, then rerun the build:
  ```bash
  rm -rf ~/cloud-computing/.aws-sam ~/cloud-computing/frontend/node_modules ~/.npm ~/.cache ~/.nvm/.cache
  ```
- The first `sam deploy` lists what it will create and asks **"Deploy this changeset?"**. Type `y`.
- When it finishes, the outputs include **`WebsiteUrl`**. That's the app's address, so save it. To see the outputs again:
```bash
aws cloudformation describe-stacks --stack-name studypartner --query "Stacks[0].Outputs" --output table
```
- Everything deployed is pay-per-use. When nobody is using it, it costs about $0.

## Step 3: Create logins
There's no sign-up page. You create each person's account:
```bash
python3 scripts/create_user.py --email you@example.com
```
It asks you to type a password (at least 10 characters). Repeat for each teammate, and send each person their password privately. If someone forgets theirs, run the same command with `--reset`.

## Step 4: Test the whole pipeline
Upload a small PDF of about 5 slides to CloudShell, then run:
```bash
python3 scripts/try_pipeline.py ~/SMALL-FILE.pdf --email you@example.com
```
It signs in, uploads the PDF, shows progress, and prints a slide explanation, the start of the study guide, and the cost.

Then open **`WebsiteUrl`** in your browser and do the same thing through the app.

## Updating after teammates' changes are merged
```bash
cd ~/cloud-computing && git pull
bash scripts/build_web.sh && sam build && sam deploy
```

---

## If something goes wrong
- **`AccessDenied` / "explicit deny in a service control policy":** the lab blocks that service. Tell Claude or Codex the exact message.
- **`ExpiredToken`** or the session ends: start the lab again and reopen CloudShell. Nothing you deployed is lost.
- **A lecture is stuck on "Processing":** in the console, open **CloudWatch → Log groups → `/aws/lambda/studypartner-process`** to see what happened. Lectures with no progress for 75 minutes are marked failed automatically.
- **"Daily budget reached":** that's the safety limit working. It resets at midnight UTC.
- **`sam deploy` says the bucket already exists:** someone else used the same stack name in this account. Use `sam deploy --stack-name studypartner2`, in lowercase.

## Shutting it all down (end of project)
1. Empty the data bucket: in **S3**, select `studypartner-data-<account>`, click **Empty**, and confirm. This deletes all uploaded lectures and generated content.
2. Then run:
```bash
sam delete --stack-name studypartner
```
3. A day later, check the lab's "Used $X" counter to make sure it stopped going up.

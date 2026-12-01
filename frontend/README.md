# StudyPartner AI: frontend

The website students use: sign in, create courses, upload lecture PDFs, watch them being processed, read the explanation next to each slide, and open the study guide.

Built with React, TypeScript, Vite and Tailwind CSS. It talks to the backend described in [`docs/API.md`](../docs/API.md).

## Look at it on your own computer (no AWS needed)

You need [Node.js](https://nodejs.org) 22 or newer.

```bash
cd frontend
npm install
cp .env.example .env.local     # Windows PowerShell: Copy-Item .env.example .env.local
npm run dev
```

Then open the address it prints (usually http://localhost:5173).

`.env.example` turns on **demo mode** (`VITE_USE_MOCK_API=true`). In demo mode:

- Any email and password signs you in.
- You get a sample course with a finished five-slide lecture (with maths, a worked example and a study guide) and one failed upload, so you can see every screen. Slide 4 is a "build" of slide 3 (only what is new is explained) and slide 5 is a section divider (a one-line card, no explanation).
- The sample lecture also has hand-written **flashcards** and a **practice quiz** (with a calculation question). "Generating" a new quiz or deck takes a few pretend seconds and picks from that sample content.
- You can upload your own PDF. It is shown in the viewer and "processed" with a pretend progress bar. **No AI is called**, so the explanations for your own PDF are placeholder text.
- Tip: a file with `fail` in its name (for example `fail-test.pdf`) pretends to fail, so you can see the error state.
- Nothing is saved, and nothing is sent to AWS. Reloading the page resets everything.

A yellow "Sample data" bar is shown at the top the whole time, so demo mode can't be mistaken for the real thing.

## Connect it to the real backend

The app needs one thing: the address of the API.

**When it is deployed**, the hosting server provides it. On start-up the app asks for `/config.json` and expects:

```json
{ "apiUrl": "https://....lambda-url.us-east-1.on.aws/" }
```

**On your own computer**, put it in `frontend/.env.local` instead:

```bash
VITE_USE_MOCK_API=false
VITE_API_URL=https://....lambda-url.us-east-1.on.aws
```

Then run `npm run dev` again. If `/config.json` has an `apiUrl` it wins; otherwise `VITE_API_URL` is used. A trailing `/` on the address is fine either way. If neither is set, the app shows a "not set up yet" page that says what is missing.

Accounts are created by the project owner (there is no sign-up or password reset in the app). Never put passwords or keys in `.env.local` or anywhere in this repo.

For the real backend to work from a browser, two things must be allowed on the AWS side (the owner sets these up):

- the API must accept requests from the website's address (CORS), including the `Authorization` header;
- the S3 data bucket must accept `POST` (uploads) and `GET` (viewing the PDF) from the website's address (CORS).

## Build it for the real site

```bash
npm run build
```

This checks the code and writes the finished site to `frontend/dist`. The owner uploads that folder to the hosting (the hosting setup is a separate piece of work). Notes for whoever sets up hosting:

- Every unknown path (for example `/courses/123/lectures`) must return `index.html`, because the app handles its own page addresses.
- `dist` contains binary files (fonts, `.wasm`, PDF.js data under `dist/pdfjs/`). They must be served unchanged, with sensible content types (`.mjs`/`.js` as JavaScript, `.wasm` as `application/wasm`).
- `config.json` is **not** part of the build. The hosting server provides it.
- A real build contains no sample data. Demo mode is only included when the site is built with `VITE_USE_MOCK_API=true`.

To try the built site locally: `npm run preview`.

## Checks

| Command | What it does |
|---|---|
| `npm run build` | Type-checks and builds the site into `dist` |
| `npm run lint` | Looks for common mistakes in the code |
| `npm test` | Runs the unit tests |

Please run all three before opening a pull request.

## Where things are

```
frontend/
  index.html              the single HTML page
  .env.example            the settings, with explanations
  scripts/                copies PDF.js helper files into public/pdfjs (runs automatically)
  src/
    main.tsx, App.tsx     start-up and the list of pages
    config.ts             finds the API address (/config.json, then VITE_API_URL)
    api/                  everything that talks to the backend
      types.ts              the data shapes from docs/API.md
      client.ts             one function per API endpoint
      http.ts               adds the login token, turns errors into messages
      upload.ts             sends a PDF straight to S3 (presigned POST)
      queries.ts            loading and caching of data for the pages
    auth/                 sign-in, the saved session, protecting pages
    features/             upload queue and live progress (status check every 3 s)
    components/           reusable pieces (buttons, dialogs, sidebar, lecture rows, Markdown)
    pages/                one file per screen
      viewer/               the PDF slide viewer and the explanation panel
      course/               the tabs inside a course
    mocks/                DEMO MODE ONLY: sample data and a pretend backend
    lib/                  small helpers (formatting, theme, maths clean-up)
```

## Good to know

- **The API contract is `docs/API.md`.** If an endpoint or a data shape changes, change that file, the backend and `src/api/types.ts` together.
- **Sign-in.** `POST /auth/login` returns a token that is kept in the browser (localStorage) until it expires. Every request sends it as `Authorization: Bearer <token>`. If the server answers 401, you are signed out and sent to the sign-in page with "Your session expired, please sign in again."
- **Uploads** follow the contract exactly: ask the API for an upload form, send every form field first and the file last straight to S3 (with no `Authorization` header), then check `/status` every 3 seconds. Files are checked in the browser first (PDF only, 25 MB at most). If the upload fails, the half-created lecture is deleted so it doesn't count towards the 20-lecture limit.
- **The PDF viewer** uses PDF.js. The link to a PDF only lasts five minutes, so the viewer asks for a new link each time, downloads the whole file straight away, and tries once more with a fresh link if storage refuses it.
- **AI text is treated as untrusted.** Markdown from the backend is rendered without raw HTML, and maths is rendered with KaTeX in its safe mode.
- **Flashcards and Practice Quiz** are "coming soon" placeholders (P1 in `SPEC.md`).
- **AI Tutor** (the last tab of a course, `pages/course/TutorTab.tsx`) is a chat about one lecture or the whole course. Each answer lists the slides it comes from as links into the viewer, and an answer that is not backed by your slides is marked "Not from your lecture materials". The conversation is kept in the browser tab only (sessionStorage); the server stores none of it. In demo mode the answers are hand-written samples for the sample lecture.
- **Light and dark mode** follow your device by default. Change it in Settings or with the sun/moon button.

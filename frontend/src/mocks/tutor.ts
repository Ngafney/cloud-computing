/**
 * MOCK MODE ONLY (VITE_USE_MOCK_API=true): a stand-in for POST /chat.
 *
 * No AI is called. For the sample lecture the answers below are hand-written
 * and cite the sample slides, so the chat (citations, the "not from your
 * lecture materials" style, the daily counter) can be tried without a backend.
 * For PDFs uploaded in mock mode the reply says plainly that it is sample text.
 */
import type {
  ChatResponse,
  ChatUsage,
  Lecture,
  Slide,
  TutorCitation,
  TutorDailyMetrics,
} from '@/api/types'
import { SAMPLE_LECTURE_ID } from './sampleData'

export const MOCK_TUTOR_DAILY_LIMIT = 30
const MAX_QUESTION_CHARS = 1000
const NOT_FROM_MATERIALS = '**Not from your lecture materials:**'

export type MockTutorLecture = { lecture: Lecture; slides: Slide[] }

export type MockTutorLookup = {
  /** The lecture with its slides, or null if it does not exist. */
  lecture: (lectureId: string) => MockTutorLecture | null
  /** Every lecture of the course, or null if the course does not exist. */
  courseLectures: (courseId: string) => MockTutorLecture[] | null
}

export type MockTutorResult = { status: number; body: unknown }

type Usage = { day: string; questions: number; unsupported: number; retrievedSlides: number }
let usage: Usage = { day: '', questions: 0, unsupported: 0, retrievedSlides: 0 }

/** Test helper: forget how many questions were asked. */
export function resetMockTutor(): void {
  usage = { day: '', questions: 0, unsupported: 0, retrievedSlides: 0 }
}

const fail = (status: number, code: string, message: string): MockTutorResult => ({
  status,
  body: { error: { code, message } },
})

/* ---------- Hand-written answers for the sample lecture ---------- */

type Canned = { test: RegExp; slides: number[]; answer: string }

const SIMPLER: Record<number, string> = {
  1: String.raw`Think of it as **zooming in**. Before you know anything, every outcome is possible. Once you learn that $B$ happened, you only look at the outcomes inside $B$, and ask how many of *those* also belong to $A$ [Slide 1].

That is all the formula says:

$$P(A \mid B) = \frac{P(A \cap B)}{P(B)}$$

In the card example, knowing the card is a face card leaves 12 cards, and 4 of them are kings, so the chance of a king is $\tfrac{4}{12} = \tfrac{1}{3}$ [Slide 1].`,
  2: String.raw`Bayes' theorem is a recipe for **changing your mind when you see evidence** [Slide 2].

- Start with what you believed before: the **prior** $P(A)$.
- Ask how well your idea explains what you saw: the **likelihood** $P(B \mid A)$.
- Combine them to get what you should believe now: the **posterior** $P(A \mid B)$.

$$P(A \mid B) = \frac{P(B \mid A)\,P(A)}{P(B)}$$

The bottom part, $P(B)$, is just "how often would I see this evidence at all?", found with the law of total probability [Slide 2].`,
  3: String.raw`The slide shows why a "95% accurate" test can still be wrong most of the time [Slide 3].

Picture 10,000 patients. Only 100 are ill, and the test catches 95 of them. But 9,900 are healthy, and the test wrongly flags 5% of them: 495 people. So out of $95 + 495 = 590$ positive results, only 95 are real:

$$P(D \mid +) = \frac{95}{590} \approx 0.16$$

The healthy group is so large that its small error rate produces most of the positives. Ignoring this is the **base rate fallacy** [Slide 3].`,
}

const CANNED: Canned[] = [
  {
    test: /\b(focus|study|studying|exam|revise|summar|overview|important|key points?)\b/i,
    slides: [1, 2, 3],
    answer: String.raw`Three things carry this lecture:

1. **The definition of conditional probability**, $P(A \mid B) = \dfrac{P(A \cap B)}{P(B)}$, and the idea that knowing $B$ shrinks the sample space [Slide 1].
2. **Bayes' theorem**: be able to name the prior, likelihood and posterior, and to find the denominator with the law of total probability [Slide 2].
3. **The medical test example**: practise it until you can explain why a positive result is only about 16% likely to be real, and what the base rate has to do with it [Slide 3].

A common mistake to watch for is swapping $P(A \mid B)$ and $P(B \mid A)$ [Slide 1].`,
  },
  {
    test: /\b(another|new|different|similar)\b.*\b(example|problem|question)\b|\bpractice\b/i,
    slides: [3],
    answer: String.raw`The lecture's worked example is the medical test: 1% prevalence, 95% sensitivity, 5% false positives, giving $P(D \mid +) \approx 0.16$ [Slide 3].

${NOT_FROM_MATERIALS} here is a problem built the same way. A spam filter flags 90% of spam and 2% of normal mail. 20% of all mail is spam. A message is flagged. What is the probability that it is spam?

- True positives: $0.90 \times 0.20 = 0.18$
- False positives: $0.02 \times 0.80 = 0.016$
- $P(\text{spam} \mid \text{flagged}) = \dfrac{0.18}{0.18 + 0.016} \approx 0.92$

Here the base rate is high, so a flag is very reliable. Compare that with the rare disease on the slide.`,
  },
  {
    test: /\b(difference|differ|compare|versus|vs\.?)\b/i,
    slides: [1, 2],
    answer: String.raw`$P(A \mid B)$ and $P(B \mid A)$ answer **different questions**, and they are usually not equal [Slide 1]. In the card example, $P(\text{King} \mid \text{Face}) = \tfrac{1}{3}$, but $P(\text{Face} \mid \text{King}) = 1$ [Slide 1].

The same split shows up in Bayes' theorem: the **likelihood** $P(B \mid A)$ is what you usually know, and the **posterior** $P(A \mid B)$ is what you want. The **prior** $P(A)$ is the link between them [Slide 2].`,
  },
  {
    test: /\b(equation|formula|walk me through|derive|derivation)\b/i,
    slides: [2],
    answer: String.raw`Start from the definition of conditional probability, written two ways [Slide 2]:

$$P(A \cap B) = P(A \mid B)\,P(B) = P(B \mid A)\,P(A)$$

Set the two right-hand sides equal and divide by $P(B)$:

$$P(A \mid B) = \frac{P(B \mid A)\,P(A)}{P(B)}$$

Reading it left to right: the **posterior** equals the **likelihood** times the **prior**, divided by the total probability of the evidence. That denominator is $P(B) = P(B \mid A)\,P(A) + P(B \mid \lnot A)\,P(\lnot A)$ [Slide 2].`,
  },
  {
    test: /\b(test|disease|medical|patient|false[\s-]?positives?|base[\s-]?rate|sensitivity|prevalence)\b/i,
    slides: [3],
    answer: SIMPLER[3]!,
  },
  {
    test: /\b(bayes|bayesian|prior|posterior|likelihood|total probability)\b/i,
    slides: [2],
    answer: SIMPLER[2]!,
  },
  {
    test: /\b(conditional|given|joint|sample space|venn)\b/i,
    slides: [1],
    answer: SIMPLER[1]!,
  },
]

/** "Say that again", "why is that?": questions that only make sense after an earlier answer. */
const FOLLOW_UP = /\b(again|simpler|more|another way|elaborate|why|how so|that|this|it)\b/i

/* ---------- Picking slides ---------- */

function namedSlides(question: string): number[] {
  const numbers: number[] = []
  for (const match of question.matchAll(/\bslides?\s*#?\s*(\d{1,3})(?:\s*(?:-|–|to)\s*(\d{1,3}))?/gi)) {
    const start = Number(match[1])
    const end = match[2] ? Number(match[2]) : start
    for (let n = Math.min(start, end); n <= Math.max(start, end) && numbers.length < 8; n++) {
      if (!numbers.includes(n)) numbers.push(n)
    }
  }
  return numbers
}

const STOP_WORDS = new Set('about what which when where with this that from have does your their there explain slide slides lecture give tell show'.split(' '))

/** A very small keyword search, enough to pick plausible slides in a demo. */
function bestSlides(question: string, slides: Slide[], limit = 2): Slide[] {
  const words = (question.toLowerCase().match(/[a-z]{4,}/g) ?? []).filter((word) => !STOP_WORDS.has(word))
  const scored = slides
    .map((slide) => {
      const text = `${slide.title} ${slide.explanation} ${slide.key_takeaways.join(' ')}`.toLowerCase()
      return { slide, score: words.filter((word) => text.includes(word)).length }
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.slide.slide_number - b.slide.slide_number)
  return scored.slice(0, limit).map((entry) => entry.slide)
}

function firstSentences(markdown: string, max = 260): string {
  const plain = markdown.replace(/\s+/g, ' ').trim()
  return plain.length > max ? `${plain.slice(0, max).trimEnd()}…` : plain
}

type Draft = { answer: string; cited: { lecture: Lecture; slideNumber: number }[]; supported: boolean }

function answerForLecture(question: string, source: MockTutorLecture, followUp: number[]): Draft | null {
  const { lecture, slides } = source
  const has = (n: number) => slides.some((slide) => slide.slide_number === n)
  const cite = (numbers: number[]) => numbers.filter(has).map((slideNumber) => ({ lecture, slideNumber }))
  const named = namedSlides(question).filter(has)

  if (lecture.lecture_id === SAMPLE_LECTURE_ID) {
    if (named.length > 0) {
      const answer = named.map((n) => SIMPLER[n]).filter(Boolean).join('\n\n')
      if (answer) return { answer, cited: cite(named), supported: true }
    }
    const canned = CANNED.find((entry) => entry.test.test(question))
    if (canned) return { answer: canned.answer, cited: cite(canned.slides), supported: true }
    if (followUp.length > 0 && FOLLOW_UP.test(question)) {
      const again = followUp.map((n) => SIMPLER[n]).filter(Boolean).join('\n\n')
      if (again) return { answer: `Here is the same idea once more, step by step.\n\n${again}`, cited: cite(followUp), supported: true }
    }
    return null
  }

  // A PDF uploaded in mock mode: there is no AI, so say so and point at the closest slides.
  const picked = named.length > 0 ? slides.filter((s) => named.includes(s.slide_number)) : bestSlides(question, slides)
  if (picked.length === 0) return null
  const lines = picked.map(
    (slide) => `- **${slide.title}**: ${firstSentences(slide.explanation)} [Slide ${slide.slide_number}]`,
  )
  return {
    answer: `**Sample answer (demo mode).** No AI model was called. With the real backend connected, the tutor answers from these slides:\n\n${lines.join('\n')}`,
    cited: cite(picked.map((slide) => slide.slide_number)),
    supported: true,
  }
}

function inventedUsage(question: string, answer: string, slides: number): ChatUsage {
  const input = 600 + slides * 450 + Math.round(question.length / 4)
  const output = Math.round(answer.length / 4)
  return {
    input_tokens: input,
    output_tokens: output,
    embedding_tokens: 0,
    retrieval_ms: 40 + slides * 15,
    inference_ms: 900 + output * 4,
    estimated_cost_usd: Number(((input * 0.06 + output * 0.24) / 1_000_000).toFixed(6)),
    retrieval_mode: 'keyword',
    retrieved_slides: slides,
    image_attached: false,
  }
}

/* ---------- The route ---------- */

export function mockTutorChat(body: Record<string, unknown>, lookup: MockTutorLookup, now: number): MockTutorResult {
  const question = typeof body.question === 'string' ? body.question.trim() : ''
  if (!question) return fail(400, 'validation_error', "'question' is required.")
  if (question.length > MAX_QUESTION_CHARS) {
    return fail(400, 'validation_error', `'question' must be at most 1,000 characters.`)
  }
  const scope = body.scope as { type?: unknown; lecture_id?: unknown; course_id?: unknown } | null | undefined
  if (!scope || typeof scope !== 'object' || (scope.type !== 'lecture' && scope.type !== 'course')) {
    return fail(400, 'validation_error', "'scope' must name a lecture or a course.")
  }
  if (body.history !== undefined && !Array.isArray(body.history)) {
    return fail(400, 'validation_error', "'history' must be a list of {role, content} turns.")
  }

  let sources: MockTutorLecture[]
  if (scope.type === 'lecture') {
    const found = typeof scope.lecture_id === 'string' ? lookup.lecture(scope.lecture_id) : null
    if (!found) return fail(404, 'not_found', 'Lecture not found.')
    if (found.lecture.status !== 'completed') {
      return fail(409, 'lecture_not_ready', 'This lecture is not ready yet. The tutor can answer questions about it as soon as it has been processed.')
    }
    sources = [found]
  } else {
    const found = typeof scope.course_id === 'string' ? lookup.courseLectures(scope.course_id) : null
    if (!found) return fail(404, 'not_found', 'Course not found.')
    sources = found.filter((entry) => entry.lecture.status === 'completed')
    if (sources.length === 0) {
      return fail(409, 'tutor_not_ready', 'This course has no processed lectures yet. Upload a lecture and wait until it is ready, then ask again.')
    }
  }

  const day = new Date(now).toISOString().slice(0, 10)
  if (usage.day !== day) usage = { day, questions: 0, unsupported: 0, retrievedSlides: 0 }
  if (usage.questions >= MOCK_TUTOR_DAILY_LIMIT) {
    return fail(429, 'tutor_limit_reached', `You have used all ${MOCK_TUTOR_DAILY_LIMIT} tutor questions for today. The limit resets at midnight UTC, and your slides and study guides are still available.`)
  }

  // Slides cited in the previous answer, so "explain that again" has a subject.
  const history = (body.history as { role?: unknown; citations?: unknown }[] | undefined) ?? []
  const lastAnswer = [...history].reverse().find((turn) => turn?.role === 'assistant')
  const followUp = Array.isArray(lastAnswer?.citations)
    ? (lastAnswer.citations as { slide_number?: unknown }[])
        .map((citation) => citation?.slide_number)
        .filter((n): n is number => typeof n === 'number')
    : []

  let draft: Draft | null = null
  for (const source of sources) {
    draft = answerForLecture(question, source, followUp)
    if (draft) break
  }
  draft ??= {
    answer: `Your lecture materials don't cover this.\n\n${NOT_FROM_MATERIALS} this is demo mode, so no AI model was called and there is no general-knowledge answer either. Try a question about the sample lecture, for example "Explain slide 2 in simpler terms."`,
    cited: [],
    supported: false,
  }

  const withTitles = scope.type === 'course' && sources.length > 1
  const citations: TutorCitation[] = draft.cited.map(({ lecture, slideNumber }) => ({
    lecture_id: lecture.lecture_id,
    lecture_title: lecture.title,
    slide_number: slideNumber,
  }))
  const answer = withTitles
    ? draft.answer.replace(/\[Slide (\d+)\]/g, (_match, n: string) => `[${draft.cited[0]?.lecture.title ?? 'Lecture'} · Slide ${n}]`)
    : draft.answer

  usage.questions += 1
  usage.retrievedSlides += citations.length
  if (!draft.supported) usage.unsupported += 1
  const reply: ChatResponse = {
    answer,
    citations,
    supported: draft.supported,
    usage: inventedUsage(question, answer, citations.length),
    remaining_today: MOCK_TUTOR_DAILY_LIMIT - usage.questions,
  }
  return { status: 200, body: reply }
}

/** The `tutor` array of GET /metrics: invented numbers for the questions asked in this tab. */
export function mockTutorMetrics(): TutorDailyMetrics[] {
  if (usage.questions === 0) return []
  const input = usage.questions * 1500
  const output = usage.questions * 220
  const cost = Number(((input * 0.06 + output * 0.24) / 1_000_000).toFixed(6))
  return [
    {
      day: usage.day,
      questions: usage.questions,
      input_tokens: input,
      output_tokens: output,
      embedding_tokens: 0,
      retrieved_slides: usage.retrievedSlides,
      retrieval_ms: usage.questions * 60,
      inference_ms: usage.questions * 1800,
      avg_retrieval_ms: 60,
      avg_inference_ms: 1800,
      estimated_cost_usd: cost,
      avg_cost_usd: Number((cost / usage.questions).toFixed(6)),
      semantic: 0,
      keyword: usage.questions,
      hybrid: 0,
      images: 0,
      unsupported: usage.unsupported,
    },
  ]
}

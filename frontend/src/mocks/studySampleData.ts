/**
 * SAMPLE FLASHCARDS AND QUIZ QUESTIONS FOR MOCK MODE ONLY (VITE_USE_MOCK_API=true).
 *
 * Hand-written for the sample lecture in sampleData.ts (conditional probability
 * and Bayes' theorem). None of this was produced by the AI pipeline, and none
 * of it is included in a build with the flag off.
 */
import type { Flashcard, QuizAnswer, QuizQuestion } from '@/api/studyTypes'
import type { Slide } from '@/api/types'

/** A question as the (mock) server stores it: with the answer and explanation. */
export type StoredQuestion = Omit<QuizQuestion, 'answer' | 'explanation'> & {
  answer: QuizAnswer
  explanation: string
}

type CardSeed = Omit<Flashcard, 'card_id'>

const cards: CardSeed[] = [
  {
    type: 'concept',
    slide_numbers: [1],
    front: String.raw`Why does learning that $B$ happened change the probability of $A$?`,
    back: String.raw`Knowing $B$ **shrinks the sample space** to the outcomes inside $B$. Only the part of $A$ that overlaps $B$ can still happen, and dividing by $P(B)$ rescales things so the probabilities inside $B$ add up to 1 again.`,
  },
  {
    type: 'formula',
    slide_numbers: [1],
    front: 'State the definition of conditional probability, including the condition it needs.',
    back: String.raw`$$P(A \mid B) = \frac{P(A \cap B)}{P(B)}, \qquad P(B) > 0$$

You cannot condition on an event that never happens.`,
  },
  {
    type: 'definition',
    slide_numbers: [1],
    front: String.raw`What is the joint probability $P(A \cap B)$?`,
    back: String.raw`The probability that $A$ **and** $B$ both happen. It is the numerator of the conditional probability formula.`,
  },
  {
    type: 'application',
    slide_numbers: [1],
    front: 'One card is drawn from a standard deck. Given that it is a face card, how likely is it to be a king?',
    back: String.raw`There are 12 face cards and 4 of them are kings:

$$P(\text{King} \mid \text{Face}) = \frac{4/52}{12/52} = \frac{1}{3}$$`,
  },
  {
    type: 'comparison',
    slide_numbers: [1, 2],
    front: String.raw`How is $P(A \mid B)$ different from $P(B \mid A)$?`,
    back: String.raw`They condition on different events and are usually **not** equal. $P(+ \mid D)$ is how often an ill patient tests positive; $P(D \mid +)$ is how often a positive patient is ill. Bayes' theorem converts one into the other.`,
  },
  {
    type: 'concept',
    slide_numbers: [1],
    front: String.raw`What does it tell you if $P(A \mid B) = P(A)$?`,
    back: String.raw`Learning $B$ did not change the probability of $A$, so the two events are **independent**.

**Supplemental:** equivalently, $P(A \cap B) = P(A)\,P(B)$.`,
  },
  {
    type: 'formula',
    slide_numbers: [2],
    front: "Write Bayes' theorem and name each of its parts.",
    back: String.raw`$$P(A \mid B) = \frac{P(B \mid A)\,P(A)}{P(B)}$$

- $P(A)$: the **prior**
- $P(B \mid A)$: the **likelihood**
- $P(B)$: the total probability of the evidence
- $P(A \mid B)$: the **posterior**`,
  },
  {
    type: 'definition',
    slide_numbers: [2],
    front: 'What is a *prior*, and what is a *posterior*?',
    back: String.raw`The **prior** $P(A)$ is your belief before seeing the evidence. The **posterior** $P(A \mid B)$ is your belief after taking the evidence $B$ into account.`,
  },
  {
    type: 'concept',
    slide_numbers: [2],
    front: "Where does Bayes' theorem come from? Does it need a new assumption?",
    back: String.raw`No. Write the joint probability two ways, $P(A \cap B) = P(A \mid B)\,P(B)$ and $P(A \cap B) = P(B \mid A)\,P(A)$, set them equal and divide by $P(B)$.`,
  },
  {
    type: 'formula',
    slide_numbers: [2],
    front: String.raw`How do you find the denominator $P(B)$ when the problem does not give it?`,
    back: String.raw`With the **law of total probability**: add up every way the evidence can occur.

$$P(B) = P(B \mid A)\,P(A) + P(B \mid \lnot A)\,P(\lnot A)$$`,
  },
  {
    type: 'application',
    slide_numbers: [2],
    front:
      'Factory X makes 60% of all parts (2% faulty) and factory Y makes 40% (5% faulty). A part is faulty. Which factory most likely made it?',
    back: String.raw`**Supplemental:** $P(F) = 0.05 \times 0.40 + 0.02 \times 0.60 = 0.032$, so

$$P(Y \mid F) = \frac{0.020}{0.032} = 0.625$$

Factory Y, even though it makes fewer parts.`,
  },
  {
    type: 'definition',
    slide_numbers: [3],
    front: 'In a medical test, what are *sensitivity* and the *false-positive rate*?',
    back: String.raw`**Sensitivity** is $P(+ \mid D)$: how often the test is positive for someone who is ill. The **false-positive rate** is $P(+ \mid \lnot D)$: how often it is positive for someone who is healthy.`,
  },
  {
    type: 'application',
    slide_numbers: [3],
    front:
      'A disease affects 1% of patients. A test detects 95% of cases and wrongly flags 5% of healthy patients. How likely is a positive patient to be ill?',
    back: String.raw`$$P(D \mid +) = \frac{0.95 \times 0.01}{0.95 \times 0.01 + 0.05 \times 0.99} = \frac{0.0095}{0.059} \approx 0.161$$

Only about **16%**.`,
  },
  {
    type: 'concept',
    slide_numbers: [3],
    front: 'Why can an accurate test still be wrong most of the time it says "positive"?',
    back: 'When the condition is rare, the healthy group is far larger than the ill group. Even a small error rate on that large group produces more false positives than there are true positives.',
  },
  {
    type: 'definition',
    slide_numbers: [3],
    front: 'What is the *base rate fallacy*?',
    back: 'Judging how likely something is after seeing evidence while ignoring how rare it was to begin with (the prior, or base rate).',
  },
  {
    type: 'comparison',
    slide_numbers: [3],
    front: 'For a rare disease, which helps a positive result more: higher sensitivity or a lower false-positive rate?',
    back: String.raw`A **lower false-positive rate**. Raising sensitivity from 95% to 99% moves $P(D \mid +)$ from about 16% to about 17%; cutting false positives from 5% to 1% moves it to about 49%, because false positives dominate the denominator.`,
  },
]

export const sampleFlashcards: Flashcard[] = cards.map((card, index) => ({
  card_id: `c${String(index + 1).padStart(2, '0')}`,
  ...card,
}))

type QuestionSeed = Omit<StoredQuestion, 'question_id'>

/** Mixed on purpose, so a short quiz still has several question types. */
export const sampleQuestionBank: QuestionSeed[] = [
  {
    type: 'multiple_choice',
    difficulty: 'easy',
    slide_numbers: [1],
    prompt: String.raw`What does $P(A \mid B)$ mean?`,
    choices: [
      String.raw`The probability that $A$ and $B$ both happen`,
      String.raw`The probability of $A$, given that $B$ has happened`,
      String.raw`The probability of $B$, given that $A$ has happened`,
      String.raw`The probability of $A$ divided by the probability of $B$`,
    ],
    answer: 1,
    explanation: String.raw`The bar reads "given": $B$ is known to have happened and we ask about $A$ (Slide 1). "Both happen" is the joint probability $P(A \cap B)$, which is only the numerator of the formula.`,
  },
  {
    type: 'true_false',
    difficulty: 'easy',
    slide_numbers: [1],
    prompt: String.raw`$P(A \mid B)$ and $P(B \mid A)$ are always equal.`,
    answer: false,
    explanation: String.raw`They are different questions with different answers (Slide 1). They only coincide in special cases, for example when $P(A) = P(B)$.`,
  },
  {
    type: 'computational',
    difficulty: 'medium',
    slide_numbers: [3],
    prompt: String.raw`A disease affects 1% of patients. A test detects 95% of true cases and gives a false positive for 5% of healthy patients. A patient tests positive. What is $P(D \mid +)$? Give a decimal rounded to 3 significant figures.`,
    answer: 0.1610169492,
    tolerance: 0.01,
    explanation: String.raw`Bayes' theorem with the denominator expanded (Slide 3):

$$P(D \mid +) = \frac{0.95 \times 0.01}{0.95 \times 0.01 + 0.05 \times 0.99} = \frac{0.0095}{0.059} \approx 0.161$$`,
  },
  {
    type: 'short_answer',
    difficulty: 'medium',
    slide_numbers: [2],
    prompt: 'In one or two sentences, explain the difference between a prior and a posterior.',
    answer: String.raw`The prior $P(A)$ is the probability of the hypothesis before seeing the evidence. The posterior $P(A \mid B)$ is its probability after the evidence $B$ has been taken into account.`,
    rubric: '- Prior: belief before the evidence\n- Posterior: belief after the evidence\n- The evidence is what turns one into the other',
    explanation: "Bayes' theorem is the rule that updates the prior into the posterior (Slide 2).",
  },
  {
    type: 'multiple_choice',
    difficulty: 'medium',
    slide_numbers: [2],
    prompt: String.raw`In Bayes' theorem, $P(A \mid B) = \dfrac{P(B \mid A)\,P(A)}{P(B)}$, which term is the **likelihood**?`,
    choices: [String.raw`$P(A)$`, String.raw`$P(B)$`, String.raw`$P(A \mid B)$`, String.raw`$P(B \mid A)$`],
    answer: 3,
    explanation: String.raw`The likelihood $P(B \mid A)$ says how probable the evidence is if the hypothesis is true (Slide 2). $P(A)$ is the prior, the tempting wrong choice, because it also sits in the numerator.`,
  },
  {
    type: 'true_false',
    difficulty: 'easy',
    slide_numbers: [1],
    prompt: String.raw`The conditional probability $P(A \mid B)$ is only defined when $P(B) > 0$.`,
    answer: true,
    explanation: String.raw`The definition divides by $P(B)$, so you cannot condition on an event that never happens (Slide 1).`,
  },
  {
    type: 'conceptual',
    difficulty: 'hard',
    slide_numbers: [3],
    prompt:
      'For the medical test on slide 3 (1% prevalence, 95% sensitivity, 5% false positives), which change would raise the chance that a positive patient is really ill more: raising the sensitivity to 99%, or cutting the false-positive rate to 1%? Explain why.',
    answer: String.raw`Cutting the false-positive rate. With 99% sensitivity, $P(D \mid +) = \frac{0.0099}{0.0099 + 0.0495} \approx 0.17$, almost unchanged. With a 1% false-positive rate, $P(D \mid +) = \frac{0.0095}{0.0095 + 0.0099} \approx 0.49$. The healthy group is so large that its false positives dominate the denominator.`,
    rubric:
      '- Chooses the lower false-positive rate\n- Notes that false positives from the large healthy group dominate\n- Supports it with numbers or a clear size argument',
    explanation: 'This is the base rate at work: when a condition is rare, the error rate on healthy patients matters most (Slide 3).',
  },
  {
    type: 'computational',
    difficulty: 'easy',
    slide_numbers: [1],
    prompt:
      'One card is drawn from a standard 52-card deck. Given that it is a face card (jack, queen or king), what is the probability that it is a king? Give a decimal rounded to 3 significant figures.',
    answer: 0.3333333333,
    tolerance: 0.01,
    explanation: String.raw`There are 12 face cards and 4 kings, so $P(\text{King} \mid \text{Face}) = \frac{4/52}{12/52} = \frac{1}{3} \approx 0.333$ (Slide 1).`,
  },
  {
    type: 'multiple_choice',
    difficulty: 'medium',
    slide_numbers: [3],
    prompt:
      'A test is 95% sensitive with a 5% false-positive rate, and 1% of patients have the disease. Why are only about 16% of positive results real?',
    choices: [
      'Because healthy patients vastly outnumber ill ones, so their false positives outnumber the true positives',
      'Because the test misses most of the patients who are ill',
      'Because the sensitivity and the false-positive rate cancel each other out',
      'Because a positive result is wrong 84% of the time for every group of patients',
    ],
    answer: 0,
    explanation:
      'Out of 10,000 patients, 95 of the 100 ill ones test positive, but so do 495 of the 9,900 healthy ones (Slide 3). The test does not miss most ill patients: it finds 95% of them.',
  },
  {
    type: 'true_false',
    difficulty: 'hard',
    slide_numbers: [3],
    prompt: 'If a test is 95% sensitive, then 95% of the patients who test positive have the disease.',
    answer: false,
    explanation: String.raw`That swaps the conditional. Sensitivity is $P(+ \mid D)$; the statement is about $P(D \mid +)$, which also depends on the base rate and was only about 16% in the lecture's example (Slide 3).`,
  },
  {
    type: 'computational',
    difficulty: 'medium',
    slide_numbers: [2],
    prompt:
      'Factory X makes 60% of all parts and 2% of its parts are faulty. Factory Y makes 40% of all parts and 5% of its parts are faulty. A part is found to be faulty. What is the probability that it came from factory Y? Give a decimal.',
    answer: 0.625,
    tolerance: 0.01,
    explanation: String.raw`**Supplemental:** $P(F) = 0.05 \times 0.40 + 0.02 \times 0.60 = 0.032$, so $P(Y \mid F) = \frac{0.020}{0.032} = 0.625$. The law of total probability gives the denominator (Slide 2).`,
  },
  {
    type: 'short_answer',
    difficulty: 'easy',
    slide_numbers: [1],
    prompt: String.raw`Why do we divide by $P(B)$ in the definition of conditional probability?`,
    answer: String.raw`Once $B$ is known, $B$ is the new sample space. Dividing by $P(B)$ rescales the probabilities so that everything inside $B$ adds up to 1.`,
    rubric: '- $B$ becomes the new sample space\n- Dividing rescales so the probabilities inside $B$ sum to 1',
    explanation: 'This is the "shrinking the world" idea from the Venn diagram (Slide 1).',
  },
  {
    type: 'multiple_choice',
    difficulty: 'hard',
    slide_numbers: [2, 3],
    prompt:
      'The same test (95% sensitivity, 5% false positives) is used in a clinic where 10% of patients have the disease instead of 1%. What happens to the chance that a positive patient is ill?',
    choices: [
      'It stays at about 16%, because the test itself did not change',
      'It rises to about 95%, the sensitivity of the test',
      'It rises to about 68%',
      'It falls, because more ill patients means more missed cases',
    ],
    answer: 2,
    explanation: String.raw`**Supplemental:** $P(D \mid +) = \frac{0.95 \times 0.10}{0.95 \times 0.10 + 0.05 \times 0.90} = \frac{0.095}{0.140} \approx 0.68$. The posterior depends on the prior as well as on the test (Slides 2-3).`,
  },
  {
    type: 'true_false',
    difficulty: 'medium',
    slide_numbers: [2],
    prompt: "Bayes' theorem needs an extra assumption beyond the definition of conditional probability.",
    answer: false,
    explanation: String.raw`It is the definition written twice, as $P(A \mid B)\,P(B)$ and as $P(B \mid A)\,P(A)$, and set equal (Slide 2).`,
  },
  {
    type: 'conceptual',
    difficulty: 'medium',
    slide_numbers: [3],
    prompt:
      'Explain the medical-test result to a friend using counts out of 10,000 people instead of probabilities.',
    answer:
      'Of 10,000 people, 100 are ill and 95 of them test positive. The other 9,900 are healthy, and 5% of them (495) also test positive. So there are 590 positives, and only 95 of them, about 16%, are really ill.',
    rubric:
      '- 100 ill, 95 of them positive\n- 9,900 healthy, 495 of them positive\n- 95 out of 590 positives are real, about 16%',
    explanation: 'Whole numbers make the base rate visible: the healthy group is 99 times larger (Slide 3).',
  },
  {
    type: 'computational',
    difficulty: 'hard',
    slide_numbers: [3],
    prompt: String.raw`The patient from the lecture's example (1% prevalence, 95% sensitivity, 5% false positives) takes a second, independent test and is positive again. What is $P(D \mid ++)$? Give a decimal rounded to 3 significant figures.`,
    answer: 0.7847826087,
    tolerance: 0.01,
    explanation: String.raw`**Supplemental:** both tests must be positive, so

$$P(D \mid ++) = \frac{0.95^2 \times 0.01}{0.95^2 \times 0.01 + 0.05^2 \times 0.99} = \frac{0.009025}{0.0115} \approx 0.785$$

Each new piece of evidence updates the previous answer (Slide 3).`,
  },
]

const MOCK_NOTE = '**Sample card (mock mode).** No AI model was called.'

/** Placeholder cards for PDFs uploaded while in mock mode: two per slide, at most 30. */
export function placeholderFlashcards(slides: Slide[]): Flashcard[] {
  const types = ['concept', 'definition', 'application', 'comparison', 'formula'] as const
  const seeds: CardSeed[] = []
  for (const slide of slides.slice(0, 15)) {
    seeds.push({
      type: types[seeds.length % types.length]!,
      slide_numbers: [slide.slide_number],
      front: `What is the main idea of slide ${slide.slide_number}?`,
      back: `${MOCK_NOTE} With the real backend connected, this side explains the idea behind “${slide.title}”.`,
    })
    seeds.push({
      type: types[seeds.length % types.length]!,
      slide_numbers: [slide.slide_number],
      front: `How would you explain slide ${slide.slide_number} to a classmate who missed the lecture?`,
      back: `${MOCK_NOTE} Real cards test understanding, not just recall, and link back to their slide.`,
    })
  }
  return seeds.map((card, index) => ({ card_id: `c${String(index + 1).padStart(2, '0')}`, ...card }))
}

/** One placeholder question of the given type, for PDFs uploaded while in mock mode. */
export function placeholderQuestion(
  type: QuizQuestion['type'],
  number: number,
  slide: Slide | undefined,
  difficulty: QuizQuestion['difficulty'],
): QuestionSeed {
  const base = { type, difficulty, slide_numbers: slide ? [slide.slide_number] : [] }
  const explanation =
    'Sample explanation (mock mode). With the real backend connected, this explains the answer and points to the slide.'
  switch (type) {
    case 'multiple_choice':
      return {
        ...base,
        prompt: `Sample question ${number} (mock mode). The first choice is the one marked as correct.`,
        choices: ['The correct answer', 'A common misconception', 'A nearby idea', 'A calculation slip'],
        answer: 0,
        explanation,
      }
    case 'true_false':
      return {
        ...base,
        prompt: `Sample statement ${number} (mock mode): this quiz was written without calling an AI model.`,
        answer: true,
        explanation,
      }
    case 'computational':
      return {
        ...base,
        prompt: String.raw`Sample calculation ${number} (mock mode): what is $\frac{${number}}{4}$ as a decimal?`,
        answer: number / 4,
        tolerance: 0.01,
        explanation,
      }
    default:
      return {
        ...base,
        prompt: `Sample question ${number} (mock mode): in a sentence, what is ${slide ? `slide ${slide.slide_number}` : 'this lecture'} about?`,
        answer: slide ? `It covers “${slide.title}”.` : 'It covers the topic of the lecture.',
        rubric: '- Names the topic\n- Says why it matters',
        explanation,
      }
  }
}

/**
 * SAMPLE DATA FOR MOCK MODE ONLY (VITE_USE_MOCK_API=true).
 *
 * Hand-written example content so teammates can look at the interface without
 * a backend. None of this was produced by the AI pipeline, the numbers are not
 * measurements, and none of it is included in a build with the flag off.
 */
import type { LectureMetrics, Slide } from '@/api/types'

export const SAMPLE_USER_ID = '00000000-0000-4000-8000-000000000001'
export const SAMPLE_COURSE_ID = '00000000-0000-4000-8000-0000000000c1'
export const SAMPLE_LECTURE_ID = '00000000-0000-4000-8000-0000000000a1'
export const SAMPLE_FAILED_LECTURE_ID = '00000000-0000-4000-8000-0000000000a2'

/** Shown wherever a model name appears, so nobody mistakes sample rows for real runs. */
export const SAMPLE_MODEL_ID = 'sample-data (mock mode)'

export const sampleCourse = {
  course_id: SAMPLE_COURSE_ID,
  name: 'Probability and Statistics (sample)',
  description: 'A sample course that comes with mock mode. Try uploading your own PDF too.',
}

export const sampleLecture = {
  lecture_id: SAMPLE_LECTURE_ID,
  title: "Lecture 4: Conditional Probability and Bayes' Theorem",
  original_filename: 'lecture-04-bayes.pdf',
}

export const sampleFailedLecture = {
  lecture_id: SAMPLE_FAILED_LECTURE_ID,
  title: 'Lecture 5: Random Variables (sample of a failed upload)',
  original_filename: 'lecture-05-random-variables.pdf',
  error_message: 'This PDF has 64 slides. The limit is 50 slides per lecture.',
}

export function emptyMetrics(): LectureMetrics {
  return {
    text_slides: 0,
    multimodal_slides: 0,
    input_tokens: 0,
    output_tokens: 0,
    model_invocations: 0,
    inference_ms: 0,
    retries: 0,
    estimated_cost_usd: 0,
    processing_ms: null,
    model_id: SAMPLE_MODEL_ID,
    deduplicated_from: null,
    skipped_slides: 0,
    incremental_slides: 0,
  }
}

/** Invented numbers in a believable range. Not measurements. */
export const sampleLectureMetrics: LectureMetrics = {
  text_slides: 0,
  multimodal_slides: 4,
  input_tokens: 8960,
  output_tokens: 3410,
  model_invocations: 5,
  inference_ms: 16900,
  retries: 0,
  estimated_cost_usd: 0.0014,
  processing_ms: 24600,
  model_id: SAMPLE_MODEL_ID,
  deduplicated_from: null,
  skipped_slides: 1,
  incremental_slides: 1,
}

export const sampleSlides: Slide[] = [
  {
    slide_number: 1,
    title: 'Conditional Probability',
    processing_method: 'multimodal',
    explanation: String.raw`This slide introduces **conditional probability**: the probability of an event $A$ once you already know that another event $B$ has happened. It is written $P(A \mid B)$ and read "the probability of $A$ given $B$".

The key idea is that learning $B$ *shrinks the world you are looking at*. Before, any outcome in the sample space was possible. Now only the outcomes inside $B$ are possible, so $B$ becomes the new sample space. Within that smaller world, the only way $A$ can still happen is through the outcomes that $A$ and $B$ share, which is $A \cap B$. Dividing by $P(B)$ rescales everything so the probabilities inside $B$ add up to 1 again:

$$P(A \mid B) = \frac{P(A \cap B)}{P(B)}, \qquad P(B) > 0$$

The condition $P(B) > 0$ matters: you cannot condition on something that never happens.

A common trap is to assume $P(A \mid B)$ and $P(B \mid A)$ are the same. They usually are not. The slide's card example shows this: among the 12 face cards, 4 are kings, so $P(\text{King} \mid \text{Face}) = \tfrac{4}{12} = \tfrac{1}{3}$. But every king is a face card, so $P(\text{Face} \mid \text{King}) = 1$.`,
    definitions: [
      {
        term: 'Sample space',
        definition: 'The set of all possible outcomes of an experiment, for example all 52 cards in a deck.',
      },
      {
        term: 'Event',
        definition: 'A set of outcomes you care about, such as "the card is a king".',
      },
      {
        term: 'Conditional probability',
        definition: String.raw`The probability of $A$ after restricting attention to the outcomes where $B$ occurred, written $P(A \mid B)$.`,
      },
      {
        term: 'Joint probability',
        definition: String.raw`The probability that $A$ and $B$ both happen, written $P(A \cap B)$.`,
      },
    ],
    formulas: [
      {
        latex: String.raw`P(A \mid B) = \frac{P(A \cap B)}{P(B)}`,
        meaning:
          'Of all the outcomes where B happens, the fraction in which A happens too. Only defined when B is possible.',
        variables: [
          { symbol: String.raw`P(A \mid B)`, meaning: 'Probability of A given that B has occurred' },
          { symbol: String.raw`P(A \cap B)`, meaning: 'Probability that both A and B occur' },
          { symbol: 'P(B)', meaning: 'Probability of the condition B; must be greater than 0' },
        ],
      },
    ],
    worked_examples: [
      {
        title: 'King given a face card',
        problem:
          'One card is drawn from a standard 52-card deck. Given that it is a face card (jack, queen or king), what is the probability that it is a king?',
        steps: [
          String.raw`Let $A$ = "king" and $B$ = "face card". There are 12 face cards, so $P(B) = \tfrac{12}{52}$.`,
          String.raw`Every king is a face card, so $A \cap B$ is just the 4 kings: $P(A \cap B) = \tfrac{4}{52}$.`,
          String.raw`Divide: $P(A \mid B) = \dfrac{4/52}{12/52} = \dfrac{4}{12}$.`,
        ],
        answer: String.raw`$P(\text{King} \mid \text{Face}) = \tfrac{1}{3}$`,
        source: 'lecture',
      },
    ],
    key_takeaways: [
      'Conditioning on B makes B the new sample space.',
      String.raw`$P(A \mid B) = P(A \cap B) / P(B)$, and it only makes sense when $P(B) > 0$.`,
      String.raw`$P(A \mid B)$ and $P(B \mid A)$ are different questions with different answers.`,
    ],
    questions: [
      String.raw`Why do we divide by $P(B)$ rather than by 1?`,
      String.raw`Give an example where $P(A \mid B)$ is large but $P(B \mid A)$ is small.`,
      String.raw`What does it mean if $P(A \mid B) = P(A)$?`,
    ],
    visual_description:
      'A Venn diagram with two overlapping circles labelled A and B. The overlap is labelled "A and B". It shows that once B is known, only the overlapping part of A can still occur.',
    unreadable_notes: '',
  },
  {
    slide_number: 2,
    title: "Bayes' Theorem",
    processing_method: 'multimodal',
    explanation: String.raw`**Bayes' theorem** lets you turn a conditional probability around. Often you know $P(B \mid A)$, how likely the evidence is if a hypothesis is true, but what you actually want is $P(A \mid B)$, how likely the hypothesis is now that you have seen the evidence.

It follows directly from the definition on the previous slide. The joint probability can be written two ways, $P(A \cap B) = P(A \mid B)\,P(B) = P(B \mid A)\,P(A)$. Setting them equal and dividing by $P(B)$ gives:

$$P(A \mid B) = \frac{P(B \mid A)\,P(A)}{P(B)}$$

Each piece has a name, listed on the right of the slide:

- **Prior** $P(A)$: what you believed before seeing any evidence.
- **Likelihood** $P(B \mid A)$: how well the hypothesis explains the evidence.
- **Posterior** $P(A \mid B)$: your updated belief after the evidence.

The denominator $P(B)$ is the overall chance of seeing the evidence. It is rarely given directly, so the slide adds the **law of total probability**, which splits $B$ into the part that happens with $A$ and the part that happens without it:

$$P(B) = P(B \mid A)\,P(A) + P(B \mid \lnot A)\,P(\lnot A)$$`,
    definitions: [
      { term: 'Prior', definition: String.raw`$P(A)$: the probability of the hypothesis before the evidence is considered.` },
      { term: 'Likelihood', definition: String.raw`$P(B \mid A)$: the probability of the evidence if the hypothesis is true.` },
      { term: 'Posterior', definition: String.raw`$P(A \mid B)$: the probability of the hypothesis after the evidence is taken into account.` },
      {
        term: 'Law of total probability',
        definition: 'The probability of an event is the sum of its probabilities across a set of cases that cover every possibility exactly once.',
      },
    ],
    formulas: [
      {
        latex: String.raw`P(A \mid B) = \frac{P(B \mid A)\,P(A)}{P(B)}`,
        meaning: 'Updates the prior belief in A into a posterior belief, using how well A explains the evidence B.',
        variables: [
          { symbol: String.raw`P(A \mid B)`, meaning: 'Posterior: probability of A after seeing B' },
          { symbol: String.raw`P(B \mid A)`, meaning: 'Likelihood: probability of B if A is true' },
          { symbol: 'P(A)', meaning: 'Prior: probability of A before seeing B' },
          { symbol: 'P(B)', meaning: 'Total probability of the evidence B' },
        ],
      },
      {
        latex: String.raw`P(B) = P(B \mid A)\,P(A) + P(B \mid \lnot A)\,P(\lnot A)`,
        meaning: "Computes the denominator of Bayes' theorem by adding the two ways B can happen: with A, or without A.",
        variables: [
          { symbol: String.raw`\lnot A`, meaning: 'The event that A does not happen' },
          { symbol: String.raw`P(\lnot A)`, meaning: String.raw`Equal to $1 - P(A)$` },
        ],
      },
    ],
    worked_examples: [
      {
        title: 'Which factory made the faulty part?',
        problem:
          'Factory X makes 60% of all parts and 2% of its parts are faulty. Factory Y makes 40% of all parts and 5% of its parts are faulty. A part is found to be faulty. What is the probability it came from factory Y?',
        steps: [
          String.raw`Prior: $P(Y) = 0.40$ and $P(X) = 0.60$. Likelihoods: $P(F \mid Y) = 0.05$ and $P(F \mid X) = 0.02$.`,
          String.raw`Total probability of a fault: $P(F) = 0.05 \times 0.40 + 0.02 \times 0.60 = 0.020 + 0.012 = 0.032$.`,
          String.raw`Apply Bayes' theorem: $P(Y \mid F) = \dfrac{0.05 \times 0.40}{0.032} = \dfrac{0.020}{0.032}$.`,
        ],
        answer: String.raw`$P(Y \mid F) = 0.625$. Although Y makes fewer parts, most faulty parts come from Y.`,
        source: 'supplemental',
      },
    ],
    key_takeaways: [
      "Bayes' theorem converts $P(B \\mid A)$ into $P(A \\mid B)$.",
      'Posterior is proportional to likelihood times prior.',
      'Use the law of total probability to find the denominator.',
    ],
    questions: [
      'In your own words, what is the difference between the prior and the posterior?',
      String.raw`Why can't we usually read $P(B)$ straight from the problem statement?`,
      'What happens to the posterior if the prior is extremely small?',
    ],
    visual_description: '',
    unreadable_notes: '',
  },
  {
    slide_number: 3,
    title: 'Worked Example: Medical Test',
    processing_method: 'multimodal',
    explanation: String.raw`This slide applies Bayes' theorem to a classic and surprising situation: a medical test that sounds accurate, yet a positive result still means the patient probably does **not** have the disease.

The three facts given are the **prevalence** $P(D) = 0.01$, the **sensitivity** $P(+ \mid D) = 0.95$ and the **false-positive rate** $P(+ \mid \lnot D) = 0.05$. The question asks for $P(D \mid +)$, which is the reverse of the sensitivity, so this is exactly the job Bayes' theorem was made for.

The tree diagram organises the calculation. Multiply along each branch to get a joint probability:

- Disease **and** positive: $0.01 \times 0.95 = 0.0095$
- Healthy **and** positive: $0.99 \times 0.05 = 0.0495$

Those are the only two ways to test positive, so $P(+) = 0.0095 + 0.0495 = 0.059$. The share of positives that are true positives is:

$$P(D \mid +) = \frac{0.0095}{0.0095 + 0.0495} \approx 0.161$$

So only about 16% of positive results are real. The intuition: out of 10,000 patients, 100 are ill and 95 of them test positive, but 9,900 are healthy and 495 of *them* test positive too. The healthy group is so much larger that its small error rate still produces most of the positives. Forgetting this is called the **base rate fallacy**.`,
    definitions: [
      { term: 'Prevalence', definition: 'The share of the population that has the condition. It plays the role of the prior.' },
      { term: 'Sensitivity', definition: String.raw`The probability that the test is positive for someone who has the condition, $P(+ \mid D)$.` },
      { term: 'False-positive rate', definition: String.raw`The probability that the test is positive for someone who does not have the condition, $P(+ \mid \lnot D)$.` },
      { term: 'Base rate fallacy', definition: 'Ignoring how rare something is when judging how likely it is after seeing evidence.' },
    ],
    formulas: [
      {
        latex: String.raw`P(D \mid +) = \frac{P(+ \mid D)\,P(D)}{P(+ \mid D)\,P(D) + P(+ \mid \lnot D)\,P(\lnot D)}`,
        meaning: "Bayes' theorem with the denominator expanded by the law of total probability. It gives the chance of disease after a positive test.",
        variables: [
          { symbol: 'D', meaning: 'The patient has the disease' },
          { symbol: '+', meaning: 'The test result is positive' },
          { symbol: 'P(D)', meaning: 'Prevalence, 0.01 in this example' },
          { symbol: String.raw`P(+ \mid D)`, meaning: 'Sensitivity, 0.95 in this example' },
          { symbol: String.raw`P(+ \mid \lnot D)`, meaning: 'False-positive rate, 0.05 in this example' },
        ],
      },
    ],
    worked_examples: [
      {
        title: 'Probability of disease after a positive test',
        problem:
          '1% of patients have a disease. The test detects 95% of true cases and gives a false positive for 5% of healthy patients. A patient tests positive. What is the probability they have the disease?',
        steps: [
          String.raw`Write down what is given: $P(D) = 0.01$, $P(+ \mid D) = 0.95$, $P(+ \mid \lnot D) = 0.05$, so $P(\lnot D) = 0.99$.`,
          String.raw`True positives: $P(+ \mid D)\,P(D) = 0.95 \times 0.01 = 0.0095$.`,
          String.raw`False positives: $P(+ \mid \lnot D)\,P(\lnot D) = 0.05 \times 0.99 = 0.0495$.`,
          String.raw`Total positives: $P(+) = 0.0095 + 0.0495 = 0.059$.`,
          String.raw`Bayes' theorem: $P(D \mid +) = 0.0095 / 0.059$.`,
        ],
        answer: String.raw`$P(D \mid +) \approx 0.161$, about 16%.`,
        source: 'lecture',
      },
      {
        title: 'What if the patient tests positive twice?',
        problem:
          'The same patient takes a second, independent test and it is positive again. What is the probability of disease now?',
        steps: [
          String.raw`Use the first result as the new prior: $P(D) = 0.161$ and $P(\lnot D) = 0.839$.`,
          String.raw`True positives: $0.95 \times 0.161 \approx 0.153$. False positives: $0.05 \times 0.839 \approx 0.042$.`,
          String.raw`Bayes' theorem again: $P(D \mid ++) \approx 0.153 / (0.153 + 0.042)$.`,
        ],
        answer: String.raw`$P(D \mid ++) \approx 0.78$. A second positive raises the probability from 16% to about 78%.`,
        source: 'supplemental',
      },
    ],
    key_takeaways: [
      'A positive result from an accurate test can still be more likely wrong than right when the condition is rare.',
      'Multiply along the branches of a probability tree, then add the branches that match the evidence.',
      'Always ask what the base rate (prior) is before interpreting a test result.',
    ],
    questions: [
      'How would the answer change if the prevalence were 10% instead of 1%?',
      'Which has more effect on the posterior here: raising sensitivity to 99%, or cutting the false-positive rate to 1%?',
      'Explain the result to a friend using counts out of 10,000 people rather than probabilities.',
    ],
    visual_description:
      'A probability tree. The first split is Disease (0.01) versus Healthy (0.99). Each branch splits again into a positive or negative test. The two "Positive" leaves are highlighted with their joint probabilities, 0.0095 and 0.0495.',
    unreadable_notes:
      'There is a small handwritten mark in the bottom-right corner of the slide that is too faint to read. It does not appear to affect the example.',
  },
  // A "build" slide: slide 3 again with a little added. Only what is new is explained.
  {
    slide_number: 4,
    title: 'Worked Example: Medical Test',
    processing_method: 'multimodal',
    slide_kind: 'incremental',
    builds_on: 3,
    explanation: String.raw`The slide now adds the same result **in whole numbers** (builds on Slide 3). Out of 10,000 patients, 100 have the disease and 95 of them test positive. The other 9,900 are healthy, and 495 of *them* test positive too. That makes 590 positive results, of which only 95 are real:

$$\frac{95}{95 + 495} \approx 0.161$$

It is the same 16% as before. Counting people makes the reason easy to see: the healthy group is 99 times larger, so even its small error rate produces most of the positives.`,
    definitions: [],
    formulas: [],
    worked_examples: [],
    key_takeaways: ['Rewriting probabilities as counts out of 10,000 is a quick way to check a Bayes calculation.'],
    questions: [],
    visual_description:
      'A box now frames the two "Positive" leaves of the tree, and a line under the calculation gives the counts: 95 true positives and 495 false positives.',
    unreadable_notes: '',
  },
  // A section divider: nothing to teach, so there is only a one-line note and no AI call.
  {
    slide_number: 5,
    title: 'Section: Part 2: Independent Events',
    processing_method: 'skipped',
    slide_kind: 'section',
    builds_on: null,
    explanation: 'The lecture moves on to a new part: **Part 2: Independent Events**. Also on the slide: Next lecture.',
    definitions: [],
    formulas: [],
    worked_examples: [],
    key_takeaways: [],
    questions: [],
    visual_description: '',
    unreadable_notes: '',
  },
]

export const sampleStudyGuide = String.raw`# Conditional Probability and Bayes' Theorem

## Lecture overview

This lecture answers one question: **how should a probability change when you learn something new?** It builds up in three steps. First it defines conditional probability (Slide 1), then it derives Bayes' theorem as a way of reversing a conditional probability (Slide 2), and finally it applies the theorem to a medical test where the result is far less conclusive than it first appears (Slide 3).

## Major topics

| Topic | What to know | Slides |
|---|---|---|
| Conditional probability | Definition, and why the sample space shrinks | 1 |
| Bayes' theorem | Prior, likelihood, posterior | 2 |
| Law of total probability | How to find the denominator | 2 |
| Base rates | Why rare conditions produce many false positives | 3 |

## Important definitions

- **Conditional probability** $P(A \mid B)$: the probability of $A$ restricted to the outcomes where $B$ occurred. *(Slide 1)*
- **Joint probability** $P(A \cap B)$: the probability that both events occur. *(Slide 1)*
- **Prior** $P(A)$: belief before the evidence. *(Slide 2)*
- **Likelihood** $P(B \mid A)$: how probable the evidence is if the hypothesis is true. *(Slide 2)*
- **Posterior** $P(A \mid B)$: belief after the evidence. *(Slide 2)*
- **Sensitivity** and **false-positive rate**: the two error characteristics of a test. *(Slide 3)*

## Formulas

**Conditional probability** *(Slide 1)*

$$P(A \mid B) = \frac{P(A \cap B)}{P(B)}, \qquad P(B) > 0$$

**Bayes' theorem** *(Slide 2)*

$$P(A \mid B) = \frac{P(B \mid A)\,P(A)}{P(B)}$$

**Law of total probability** *(Slide 2)*

$$P(B) = P(B \mid A)\,P(A) + P(B \mid \lnot A)\,P(\lnot A)$$

| Symbol | Meaning |
|---|---|
| $P(A \mid B)$ | Probability of $A$ given that $B$ happened |
| $P(A \cap B)$ | Probability that $A$ and $B$ both happen |
| $\lnot A$ | The event that $A$ does not happen |

## How the ideas connect

Bayes' theorem is not a new assumption. It is the definition of conditional probability written twice, once as $P(A \cap B) = P(A \mid B)\,P(B)$ and once as $P(A \cap B) = P(B \mid A)\,P(A)$, and then set equal. The law of total probability supplies the one number the theorem needs that problems rarely give you directly.

## Worked example from the lecture *(Slide 3)*

A disease affects 1% of patients. A test detects 95% of true cases and wrongly flags 5% of healthy patients.

1. True positives: $0.95 \times 0.01 = 0.0095$
2. False positives: $0.05 \times 0.99 = 0.0495$
3. $P(D \mid +) = \dfrac{0.0095}{0.0095 + 0.0495} \approx 0.161$

Only about **16%** of positive results are real.

> **Supplemental (not from the lecture):** The same patient takes a second independent test and is positive again. Using 0.161 as the new prior gives $P(D \mid ++) \approx 0.78$. Each new piece of evidence updates the previous answer.

## Common mistakes

- **Swapping the conditional.** $P(A \mid B)$ is not $P(B \mid A)$. A test that is positive for 95% of ill patients does not mean 95% of positive patients are ill.
- **Ignoring the base rate.** When a condition is rare, false positives from the large healthy group can outnumber true positives.
- **Forgetting the second term in the denominator.** $P(B)$ must include every way the evidence can occur.
- **Conditioning on an impossible event.** The definition needs $P(B) > 0$.

## Exam preparation

- Be able to derive Bayes' theorem from the definition of conditional probability in two lines.
- Practise drawing a probability tree and multiplying along its branches.
- For any test question, write down the prior, sensitivity and false-positive rate before calculating.
- Sanity-check answers with whole numbers, for example "out of 10,000 patients".
`

/** Placeholder explanation used for PDFs uploaded while in mock mode. */
export function placeholderSlide(
  slideNumber: number,
  pageText: string,
  method: 'text' | 'multimodal',
): Slide {
  const cleaned = pageText.replace(/\s+/g, ' ').trim()
  const title = cleaned ? cleaned.slice(0, 60) + (cleaned.length > 60 ? '…' : '') : `Slide ${slideNumber}`
  const excerpt = cleaned ? cleaned.slice(0, 400) + (cleaned.length > 400 ? '…' : '') : ''
  return {
    slide_number: slideNumber,
    title,
    processing_method: method,
    slide_kind: 'content',
    builds_on: null,
    explanation:
      '**Sample text (mock mode).** No AI model was called. With the real backend connected, this panel shows a full tutor-style explanation of the slide.' +
      (excerpt ? `\n\nText found on this slide:\n\n> ${excerpt.replace(/([\\`*_$[\]<>#|~])/g, '\\$1')}` : ''),
    definitions: [],
    formulas: [],
    worked_examples: [],
    key_takeaways: ['This is placeholder content. Connect the real backend to see real explanations.'],
    questions: ['What is the main idea of this slide?'],
    visual_description: '',
    unreadable_notes: excerpt ? '' : 'No selectable text was found on this slide (mock mode cannot read images).',
  }
}

export function placeholderStudyGuide(title: string, slideCount: number): string {
  return [
    `# ${title}`,
    '',
    '> **Sample text (mock mode).** No AI model was called. With the real backend connected, this page shows a study guide organised by topic, with definitions, formulas, worked examples and exam tips.',
    '',
    '## Lecture overview',
    '',
    `This upload has ${slideCount} slide${slideCount === 1 ? '' : 's'}. Open the lecture viewer to step through them.`,
    '',
    '## What a real study guide includes',
    '',
    '- Major topics and how they connect',
    '- Important definitions and formulas, with every symbol explained',
    '- Worked examples, labelled as from the lecture or supplemental',
    '- Common mistakes and exam preparation notes',
    '- References back to the original slides',
    '',
  ].join('\n')
}

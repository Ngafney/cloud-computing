import { describe, expect, it } from 'vitest'
import {
  convertBracketDelimiters,
  escapeCurrencyDollars,
  normalizeDisplayMath,
  prepareMarkdown,
  stripMathDelimiters,
} from './markdownMath'

describe('escapeCurrencyDollars', () => {
  it('keeps real inline maths', () => {
    const text = String.raw`The mean is $\mu = 5$ and $x^2$ grows fast.`
    expect(escapeCurrencyDollars(text)).toBe(text)
  })

  it('keeps maths that starts with a digit', () => {
    expect(escapeCurrencyDollars('So $5 + 3 = 8$ here.')).toBe('So $5 + 3 = 8$ here.')
  })

  it('escapes money amounts', () => {
    expect(escapeCurrencyDollars('Revenue rose from $5 million to $10 million.')).toBe(
      String.raw`Revenue rose from \$5 million to \$10 million.`,
    )
    expect(escapeCurrencyDollars('Tickets cost $10-$20.')).toBe(String.raw`Tickets cost \$10-\$20.`)
  })

  it('handles money and maths in the same sentence', () => {
    expect(escapeCurrencyDollars('It costs $20, and $x = 5$ holds.')).toBe(
      String.raw`It costs \$20, and $x = 5$ holds.`,
    )
  })

  it('escapes a lone dollar sign', () => {
    expect(escapeCurrencyDollars('Budget: $20 total')).toBe(String.raw`Budget: \$20 total`)
  })

  it('accepts spaced maths when it clearly contains LaTeX', () => {
    const text = String.raw`where $ \alpha $ is the rate`
    expect(escapeCurrencyDollars(text)).toBe(text)
  })

  it('does not pair dollars across paragraphs', () => {
    expect(escapeCurrencyDollars('Pay $5 now.\n\nThen x$ later')).toBe('Pay \\$5 now.\n\nThen x\\$ later')
  })

  it('leaves display maths and already escaped dollars alone', () => {
    const text = 'Total:\n\n$$\n5 + 10 = 15\n$$\n\nand \\$3 more'
    expect(escapeCurrencyDollars(text)).toBe(text)
  })
})

describe('normalizeDisplayMath', () => {
  it('moves single-line display maths onto its own lines', () => {
    expect(normalizeDisplayMath('$$E = mc^2$$')).toBe('$$\nE = mc^2\n$$')
  })

  it('keeps indentation, so formulas stay inside list items', () => {
    expect(normalizeDisplayMath('- item\n  $$a + b$$')).toBe('- item\n  $$\n  a + b\n  $$')
  })

  it('fixes a formula that starts on the opening line', () => {
    expect(normalizeDisplayMath('$$a = 1\n+ 2$$')).toBe('$$\na = 1\n+ 2\n$$')
  })

  it('leaves well-formed blocks and mid-sentence maths unchanged', () => {
    expect(normalizeDisplayMath('$$\nx\n$$')).toBe('$$\nx\n$$')
    expect(normalizeDisplayMath('so $$x$$ is small.')).toBe('so $$x$$ is small.')
    expect(normalizeDisplayMath('> $$\n> x\n> $$')).toBe('> $$\n> x\n> $$')
  })
})

describe('convertBracketDelimiters', () => {
  it('converts \\( \\) and \\[ \\]', () => {
    expect(convertBracketDelimiters(String.raw`Let \( x \) be real.`)).toBe('Let $x$ be real.')
    expect(convertBracketDelimiters(String.raw`\[ a^2 + b^2 \]`)).toBe('$$ a^2 + b^2 $$')
  })

  it('ignores LaTeX line breaks like \\\\[2pt]', () => {
    const text = String.raw`a \\[2pt] b`
    expect(convertBracketDelimiters(text)).toBe(text)
  })
})

describe('prepareMarkdown', () => {
  it('never touches code', () => {
    const text = 'Use `$HOME` or:\n\n```sh\necho $5 $6\n```\n'
    expect(prepareMarkdown(text)).toBe(text)
  })

  it('applies every fix together', () => {
    expect(prepareMarkdown(String.raw`Costs $5. Then \[ x = 1 \] and \(y\).`)).toBe(
      String.raw`Costs \$5. Then $$ x = 1 $$ and $y$.`,
    )
  })

  it('copes with empty input', () => {
    expect(prepareMarkdown('')).toBe('')
  })
})

describe('stripMathDelimiters', () => {
  it('removes one layer of delimiters', () => {
    expect(stripMathDelimiters('$$ x $$')).toBe('x')
    expect(stripMathDelimiters('$x$')).toBe('x')
    expect(stripMathDelimiters(String.raw`\( x \)`)).toBe('x')
    expect(stripMathDelimiters(String.raw`\[ x \]`)).toBe('x')
  })

  it('leaves bare LaTeX alone', () => {
    expect(stripMathDelimiters(String.raw`\frac{a}{b}`)).toBe(String.raw`\frac{a}{b}`)
    expect(stripMathDelimiters('$')).toBe('$')
  })
})

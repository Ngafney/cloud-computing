/**
 * Tidies AI-written Markdown before it reaches the maths renderer.
 *
 * The backend asks the model for `$...$` and `$$...$$` (docs/API.md), but
 * models are not perfectly consistent, and lecture text contains real dollar
 * signs. These helpers make the common variations render correctly:
 *
 *   - `\( x \)` and `\[ x \]`           -> `$x$` and `$$x$$`
 *   - `$$x$$` written on a single line   -> a proper centred display formula
 *   - "$5 million and $10 million"       -> stays as money, not a broken formula
 *
 * Pure functions, covered by markdownMath.test.ts.
 */

/** Matches fenced code blocks and inline code, which must be left exactly as written. */
const CODE_RE = /(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`)/g

function mapOutsideCode(source: string, transform: (text: string) => string): string {
  return source
    .split(CODE_RE)
    .map((part, index) => (index % 2 === 1 ? part : transform(part)))
    .join('')
}

/** `\[ ... \]` -> `$$ ... $$` and `\( ... \)` -> `$ ... $`. */
export function convertBracketDelimiters(text: string): string {
  return text
    .replace(/(^|[^\\])\\\[([\s\S]+?)\\\]/g, (_match, before: string, body: string) => `${before}$$${body}$$`)
    .replace(/(^|[^\\])\\\(([\s\S]+?)\\\)/g, (_match, before: string, body: string) => `${before}$${body.trim()}$`)
}

const DISPLAY_RE = /^([ \t]*(?:>[ \t]*)*)\$\$((?:(?!\$\$)[\s\S])*?)\$\$[ \t]*$/gm

/**
 * Puts the `$$` markers of a display formula on their own lines. Without this,
 * `$$x$$` on one line is shown inline, and a formula that starts on the `$$`
 * line can swallow the rest of the document.
 */
export function normalizeDisplayMath(text: string): string {
  return text.replace(DISPLAY_RE, (match, indent: string, body: string) => {
    if (!body.trim()) return match
    const opensOnOwnLine = /^[ \t]*\n/.test(body)
    const closesOnOwnLine = /\n[ \t>]*$/.test(body)
    if (opensOnOwnLine && closesOnOwnLine) return match
    let inner = body
    if (!opensOnOwnLine) inner = `\n${indent}${inner.replace(/^[ \t]+/, '')}`
    if (!closesOnOwnLine) inner = `${inner.replace(/[ \t]+$/, '')}\n${indent}`
    return `${indent}$$${inner}$$`
  })
}

const isSpace = (char: string | undefined) => char === undefined || /\s/.test(char)
const isDigit = (char: string | undefined) => char !== undefined && char >= '0' && char <= '9'

/**
 * Finds the `$` that closes an inline formula opened at `open`, or -1 if the
 * `$` at `open` is more likely a currency sign. The rule is the one Pandoc
 * uses: no space just inside the dollars, and no digit right after the closing
 * one. Formulas with spaces inside are still accepted when they clearly
 * contain LaTeX.
 */
function findInlineClose(text: string, open: number): number {
  for (let j = open + 1; j < text.length; j++) {
    const char = text[j]
    if (char === '\\') {
      j++ // skip the escaped character
      continue
    }
    if (char === '\n' && /^[ \t]*\n/.test(text.slice(j + 1))) return -1 // blank line: paragraph ended
    if (char !== '$') continue

    if (j === open + 1) return -1 // "$$" is handled by the caller
    if (isDigit(text[j + 1])) return -1
    const tight = !isSpace(text[open + 1]) && !isSpace(text[j - 1])
    const looksLikeLatex = /[\\^_{}]/.test(text.slice(open + 1, j))
    return tight || looksLikeLatex ? j : -1
  }
  return -1
}

/** Escapes dollar signs that are money rather than maths, so they are shown as typed. */
export function escapeCurrencyDollars(text: string): string {
  let out = ''
  let i = 0
  while (i < text.length) {
    const char = text[i]!
    if (char === '\\') {
      out += text.slice(i, i + 2)
      i += 2
      continue
    }
    if (char !== '$') {
      out += char
      i++
      continue
    }
    if (text[i + 1] === '$') {
      // Display formula: copy everything up to the closing "$$" untouched.
      const close = text.indexOf('$$', i + 2)
      const end = close === -1 ? text.length : close + 2
      out += text.slice(i, end)
      i = end
      continue
    }
    const close = findInlineClose(text, i)
    if (close === -1) {
      out += '\\$'
      i++
    } else {
      out += text.slice(i, close + 1)
      i = close + 1
    }
  }
  return out
}

/** Everything above, applied to the parts of the text that are not code. */
export function prepareMarkdown(source: string): string {
  return mapOutsideCode(source ?? '', (text) =>
    escapeCurrencyDollars(normalizeDisplayMath(convertBracketDelimiters(text))),
  )
}

/**
 * For fields that hold one bare formula (`formulas[].latex`, a variable's
 * `symbol`): removes maths delimiters the model may have added anyway.
 */
export function stripMathDelimiters(latex: string): string {
  let value = (latex ?? '').trim()
  const pairs: [string, string][] = [
    ['$$', '$$'],
    ['\\[', '\\]'],
    ['\\(', '\\)'],
    ['$', '$'],
  ]
  for (const [open, close] of pairs) {
    if (value.length >= open.length + close.length && value.startsWith(open) && value.endsWith(close)) {
      value = value.slice(open.length, value.length - close.length).trim()
      break
    }
  }
  return value
}

/**
 * Renders AI-written Markdown with maths (KaTeX).
 *
 * Safety: the text comes from an AI model reading untrusted PDFs, so raw HTML
 * in the Markdown is NOT rendered (react-markdown's default), and KaTeX runs
 * with `trust` off. Don't add rehype-raw here.
 *
 * This file pulls in the Markdown and KaTeX libraries, so only import it from
 * pages that are loaded on demand (the lecture viewer and the study guide).
 */
import katex from 'katex'
import 'katex/dist/katex.min.css'
import { useMemo } from 'react'
import ReactMarkdown, { type Components, type Options } from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import { cn } from '@/lib/cn'
import { prepareMarkdown, stripMathDelimiters } from '@/lib/markdownMath'

// `singleTilde: false` so "~16%" is an approximation sign, not strikethrough.
const remarkPlugins: Options['remarkPlugins'] = [[remarkGfm, { singleTilde: false }], remarkMath]
const rehypePlugins: Options['rehypePlugins'] = [[rehypeKatex, { strict: 'ignore' }]]

const components: Components = {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars -- `node` must not reach the DOM
  a: ({ node, children, ...props }) => (
    <a {...props} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ),
  // Wide tables scroll sideways instead of breaking the layout.
  // eslint-disable-next-line @typescript-eslint/no-unused-vars -- `node` must not reach the DOM
  table: ({ node, ...props }) => (
    <div className="my-4 overflow-x-auto">
      <table {...props} className="my-0" />
    </div>
  ),
}

const proseBase =
  'prose max-w-none break-words text-[15px] leading-[1.7] ' +
  'prose-headings:font-semibold prose-headings:tracking-tight ' +
  'prose-h1:mb-4 prose-h1:text-2xl prose-h2:mb-3 prose-h2:mt-9 prose-h2:text-lg ' +
  'prose-h3:mb-2 prose-h3:mt-6 prose-h3:text-base ' +
  'prose-p:my-3 prose-ul:my-3 prose-ol:my-3 prose-li:my-1 ' +
  'prose-th:text-left prose-th:text-[13px] prose-td:align-top ' +
  'prose-blockquote:rounded-r-md prose-blockquote:bg-muted/60 prose-blockquote:py-1 prose-blockquote:pr-3'

const proseCompact =
  'prose max-w-none break-words text-sm leading-relaxed prose-p:my-1.5 prose-ul:my-1.5 prose-ol:my-1.5 ' +
  'prose-li:my-0.5 [&>*:first-child]:mt-0 [&>*:last-child]:mb-0'

type MarkdownProps = {
  children: string
  /** Tighter spacing, for short pieces of text inside lists and cards. */
  compact?: boolean
  className?: string
}

export function Markdown({ children, compact = false, className }: MarkdownProps) {
  const source = useMemo(() => prepareMarkdown(children), [children])
  return (
    <div className={cn(compact ? proseCompact : proseBase, className)}>
      <ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={rehypePlugins} components={components}>
        {source}
      </ReactMarkdown>
    </div>
  )
}

type FormulaProps = {
  /** A single LaTeX formula, without `$` delimiters. */
  latex: string
  /** Centred on its own line (true) or within a line of text (false). */
  display?: boolean
  className?: string
}

/** Renders one LaTeX formula. Falls back to showing the source if it can't be parsed. */
export function Formula({ latex, display = true, className }: FormulaProps) {
  const html = useMemo(() => {
    try {
      return katex.renderToString(stripMathDelimiters(latex), {
        displayMode: display,
        throwOnError: false,
        strict: 'ignore',
        trust: false,
      })
    } catch {
      return null
    }
  }, [latex, display])

  if (html === null) {
    return <code className={cn('rounded bg-muted px-1.5 py-0.5 font-mono text-[13px]', className)}>{latex}</code>
  }
  const Tag = display ? 'div' : 'span'
  // KaTeX output is generated markup, not user HTML, and `trust` is off.
  return <Tag className={className} dangerouslySetInnerHTML={{ __html: html }} />
}

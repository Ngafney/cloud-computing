import typography from '@tailwindcss/typography'

const token = (name) => `hsl(var(--${name}) / <alpha-value>)`

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"Inter Variable"',
          'Inter',
          'ui-sans-serif',
          'system-ui',
          '-apple-system',
          '"Segoe UI"',
          'Roboto',
          'sans-serif',
        ],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      colors: {
        background: token('bg'),
        subtle: token('bg-subtle'),
        surface: token('surface'),
        muted: token('muted'),
        border: token('border'),
        'border-strong': token('border-strong'),
        foreground: token('fg'),
        'muted-foreground': token('fg-muted'),
        'subtle-foreground': token('fg-subtle'),
        primary: { DEFAULT: token('primary'), foreground: token('primary-fg') },
        accent: { DEFAULT: token('accent'), soft: token('accent-soft') },
        success: { DEFAULT: token('success'), soft: token('success-soft') },
        warning: { DEFAULT: token('warning'), soft: token('warning-soft') },
        danger: { DEFAULT: token('danger'), soft: token('danger-soft') },
        ring: token('ring'),
      },
      boxShadow: {
        pop: '0 8px 30px -8px rgb(0 0 0 / 0.18), 0 2px 6px -2px rgb(0 0 0 / 0.08)',
      },
      keyframes: {
        'fade-in': { from: { opacity: '0' }, to: { opacity: '1' } },
        'pop-in': {
          from: { opacity: '0', transform: 'translateY(4px) scale(0.98)' },
          to: { opacity: '1', transform: 'translateY(0) scale(1)' },
        },
        'slide-in-left': {
          from: { transform: 'translateX(-100%)' },
          to: { transform: 'translateX(0)' },
        },
        indeterminate: {
          '0%': { transform: 'translateX(-100%)' },
          '100%': { transform: 'translateX(350%)' },
        },
      },
      animation: {
        'fade-in': 'fade-in 150ms ease-out',
        'pop-in': 'pop-in 160ms ease-out',
        'slide-in-left': 'slide-in-left 180ms ease-out',
        indeterminate: 'indeterminate 1.4s ease-in-out infinite',
      },
      typography: () => ({
        DEFAULT: {
          css: {
            '--tw-prose-body': 'hsl(var(--fg))',
            '--tw-prose-headings': 'hsl(var(--fg))',
            '--tw-prose-lead': 'hsl(var(--fg-muted))',
            '--tw-prose-links': 'hsl(var(--accent))',
            '--tw-prose-bold': 'hsl(var(--fg))',
            '--tw-prose-counters': 'hsl(var(--fg-muted))',
            '--tw-prose-bullets': 'hsl(var(--border-strong))',
            '--tw-prose-hr': 'hsl(var(--border))',
            '--tw-prose-quotes': 'hsl(var(--fg))',
            '--tw-prose-quote-borders': 'hsl(var(--border-strong))',
            '--tw-prose-captions': 'hsl(var(--fg-muted))',
            '--tw-prose-code': 'hsl(var(--fg))',
            '--tw-prose-pre-code': 'hsl(var(--fg))',
            '--tw-prose-pre-bg': 'hsl(var(--muted))',
            '--tw-prose-th-borders': 'hsl(var(--border-strong))',
            '--tw-prose-td-borders': 'hsl(var(--border))',
            maxWidth: 'none',
            'code::before': { content: 'none' },
            'code::after': { content: 'none' },
            code: {
              backgroundColor: 'hsl(var(--muted))',
              borderRadius: '0.25rem',
              padding: '0.1em 0.3em',
              fontWeight: '500',
            },
            'pre code': { backgroundColor: 'transparent', padding: '0' },
            'blockquote p:first-of-type::before': { content: 'none' },
            'blockquote p:last-of-type::after': { content: 'none' },
            blockquote: { fontStyle: 'normal', fontWeight: '400' },
            a: { fontWeight: '500', textUnderlineOffset: '2px' },
          },
        },
      }),
    },
  },
  plugins: [typography],
}

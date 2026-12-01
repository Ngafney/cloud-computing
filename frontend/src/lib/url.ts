/** URL helpers. Pure functions, covered by helpers.test.ts. */

/** Trims spaces and trailing slashes: " https://x.aws/ " -> "https://x.aws" */
export function normalizeBaseUrl(value: string | null | undefined): string {
  return (value ?? '').trim().replace(/\/+$/, '')
}

/** Joins a base URL and a path with exactly one slash between them. */
export function joinUrl(base: string, path: string): string {
  return `${normalizeBaseUrl(base)}/${path.replace(/^\/+/, '')}`
}

/**
 * Reads the API address out of the body of `/config.json`.
 * Returns "" when the body is missing, malformed or has no usable `apiUrl`.
 */
export function apiUrlFromRuntimeConfig(body: unknown): string {
  if (!body || typeof body !== 'object') return ''
  const apiUrl = (body as { apiUrl?: unknown }).apiUrl
  return typeof apiUrl === 'string' ? normalizeBaseUrl(apiUrl) : ''
}

/**
 * App configuration.
 *
 * Where is the backend? In order:
 *   1. Mock mode (VITE_USE_MOCK_API=true): no backend, built-in sample data.
 *   2. `/config.json`, served next to the site by the hosting Lambda:
 *      {"apiUrl": "https://....lambda-url.us-east-1.on.aws/"}
 *   3. The VITE_API_URL build setting (see frontend/.env.example).
 */
import { apiUrlFromRuntimeConfig, joinUrl, normalizeBaseUrl } from '@/lib/url'

/** True when the app runs on built-in sample data instead of the real backend. */
export const USE_MOCK_API: boolean = __USE_MOCK_API__

/** Base URL used by the mock API. It is never contacted over the network. */
export const MOCK_API_URL = 'https://mock-api.studypartner.invalid'

const RUNTIME_CONFIG_PATH = '/config.json'
const RUNTIME_CONFIG_TIMEOUT_MS = 5000

let apiUrl = USE_MOCK_API ? MOCK_API_URL : normalizeBaseUrl(import.meta.env.VITE_API_URL)

/**
 * Asks the hosting server for `/config.json` and uses its `apiUrl` if present.
 * Called once before the app renders. Never throws: when the file is missing
 * or unreadable (as in local development) the VITE_API_URL value stays in use.
 */
export async function loadRuntimeConfig(): Promise<void> {
  if (USE_MOCK_API) return
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), RUNTIME_CONFIG_TIMEOUT_MS)
  try {
    const response = await fetch(RUNTIME_CONFIG_PATH, {
      cache: 'no-store',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    })
    if (response.ok) {
      const fromFile = apiUrlFromRuntimeConfig(await response.json())
      if (fromFile) apiUrl = fromFile
    }
  } catch {
    // No config.json (or it is not JSON): keep the build-time value.
  } finally {
    clearTimeout(timer)
  }
}

/** The backend's base URL without a trailing slash. "" if it is not configured. */
export function getApiUrl(): string {
  return apiUrl
}

/** Full URL for an API path such as "/courses". */
export function apiUrlFor(path: string): string {
  return joinUrl(apiUrl, path)
}

/** Names of required settings that are missing. Empty in mock mode. */
export function missingConfig(): string[] {
  if (USE_MOCK_API) return []
  return apiUrl ? [] : ['VITE_API_URL']
}

/** Upload limits, mirrored from SPEC.md section 11. The server enforces them too. */
export const MAX_PDF_BYTES = 25 * 1024 * 1024
export const MAX_SLIDES_PER_PDF = 50

/** How often to ask the server for processing progress (docs/API.md). */
export const STATUS_POLL_MS = 3000

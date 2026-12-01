/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_USE_MOCK_API?: string
  readonly VITE_API_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

/**
 * `true` only when VITE_USE_MOCK_API=true. Set in vite.config.ts as a
 * compile-time constant so sample data never ships in a real build.
 */
declare const __USE_MOCK_API__: boolean

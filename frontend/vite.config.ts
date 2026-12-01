import { fileURLToPath, URL } from 'node:url'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  // Unit tests always exercise the real HTTP code, whatever is in your .env.local.
  const useMockApi = mode !== 'test' && env.VITE_USE_MOCK_API === 'true'

  return {
    // The site is always served from the root of its domain.
    base: '/',
    plugins: [react()],
    resolve: {
      alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
    },
    define: {
      // A real boolean constant, so the bundler can drop every line of the
      // sample-data ("mock") code from the build when the flag is off.
      __USE_MOCK_API__: JSON.stringify(useMockApi),
    },
    build: {
      // pdf.js uses top-level await.
      target: 'es2022',
      chunkSizeWarningLimit: 1500,
    },
    test: {
      environment: 'node',
      include: ['src/**/*.test.ts'],
    },
  }
})

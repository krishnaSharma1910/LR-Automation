import path from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

/**
 * Every path prefix owned by the FastAPI backend. In `npm run dev`
 * Vite serves the app on its own port, so these have to be proxied
 * through to uvicorn - otherwise the browser treats the API as a
 * cross-origin call and CORS (locked to :8000) rejects it.
 *
 * Keep this in sync with the routers registered in lr/api/app.py.
 */
const API_PREFIXES = [
  '/auth',
  '/participants',
  '/companies',
  '/technologies',
  '/attendance',
  '/reporting-cycles',
  '/reconciliation',
  '/batch',
  '/analytics',
  '/users',
  '/deep-mentoring',
  '/health',
  '/openapi.json',
]

// https://vite.dev/config/
export default defineConfig({
  // Cutover (Phase 7): the app now owns "/" directly, so assets
  // resolve from the root rather than behind the temporary /next
  // mount used while both frontends ran side by side.
  base: '/',

  plugins: [react(), tailwindcss()],

  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },

  server: {
    proxy: Object.fromEntries(
      API_PREFIXES.map((prefix) => [
        prefix,
        { target: 'http://127.0.0.1:8000', changeOrigin: true },
      ]),
    ),
  },
})

/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// The browser never holds the API key. The page calls /api/... on its own address; this dev server forwards
// to the API and adds X-API-Key on the way (M10: Caddy does the same job in front of the built site).
// API_URL and API_KEY come from the repo's .env (one folder up). No VITE_ prefix, so they never reach the bundle.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '..', '')
  const target = (env.API_URL || 'http://127.0.0.1:8000').replace('//localhost', '//127.0.0.1') // IPv6 first is slow on Windows
  const key = env.API_KEY ?? ''
  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      proxy: {
        '/api': {
          target,
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ''),
          headers: key ? { 'X-API-Key': key } : {},
        },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      css: false,
    },
  }
})

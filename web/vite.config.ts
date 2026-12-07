/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// The page calls /api/... on its own address; this dev server forwards to the API (Caddy does it on the server).
// M12: no API key is added any more: you sign in on the page, and the API checks the login cookie.
// API_URL comes from the repo's .env (one folder up). No VITE_ prefix, so it never reaches the bundle.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '..', '')
  const target = (env.API_URL || 'http://127.0.0.1:8000').replace('//localhost', '//127.0.0.1') // IPv6 first is slow on Windows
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

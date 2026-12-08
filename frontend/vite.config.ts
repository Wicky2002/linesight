import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

// /api/* is proxied to the FastAPI backend, so the frontend never hardcodes its URL.
export default defineConfig({
  plugins: [react()],
  resolve: {
    // Sample API responses shared with the backend team (see docs/api-examples/README.md)
    alias: { '@examples': fileURLToPath(new URL('../docs/api-examples', import.meta.url)) },
  },
  server: {
    fs: { allow: ['..'] },
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_BACKEND_URL ?? 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})

import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// /api/* is proxied to the FastAPI backend, so the frontend never hardcodes its URL.
export default defineConfig({
  plugins: [react()],
  server: {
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

import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// La API (uvicorn src.api.main:app) escucha en el puerto 8000. En desarrollo y en `vite preview`, Vite le pasa las
// peticiones a /api y /health: la web y la API comparten origen y no hace falta CORS.
const api = process.env.NBA_CORTEX_API ?? 'http://127.0.0.1:8000'
const proxy = { '/api': api, '/health': api }

export default defineConfig({
  plugins: [react()],
  // 127.0.0.1 y no "localhost": en Windows, localhost puede resolver solo a IPv6 (::1)
  server: { host: '127.0.0.1', port: 5173, strictPort: true, proxy },
  preview: { host: '127.0.0.1', port: 4173, proxy },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    restoreMocks: true,
    unstubGlobals: true,
  },
})

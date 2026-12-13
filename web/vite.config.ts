import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // The API (`amlengine api serve`) runs on 8000; the browser sees one origin, so the session cookie just works.
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false } } },
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
})

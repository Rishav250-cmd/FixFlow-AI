import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // mockApi.js reads the hostel names from data/seed. Nothing else outside this folder is served.
  // Only the tests may also read docs, because they check the pages against the API contract.
  server: { fs: { allow: ['.', '../data/seed', ...(process.env.VITEST ? ['../docs'] : [])] } },
})

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // mockApi.js reads the hostel names from data/seed. Nothing else outside this folder is served.
  server: { fs: { allow: ['.', '../data/seed'] } },
})

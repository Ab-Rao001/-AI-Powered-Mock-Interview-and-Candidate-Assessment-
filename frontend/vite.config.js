import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // API_PROXY_TARGET: another API, e.g. a separate test copy of the app with its own database.
      '/api': process.env.API_PROXY_TARGET || 'http://127.0.0.1:8000',
    },
  },
})

import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  base: process.env.CAREERAGENT_WEB_BASE || '/',
  plugins: [vue(), tailwindcss()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: process.env.CAREERAGENT_API_TARGET || 'http://127.0.0.1:8000', xfwd: true },
    },
  },
  test: {
    include: ['tests/**/*.test.ts'],
  },
})

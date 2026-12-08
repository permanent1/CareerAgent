import { fileURLToPath } from 'node:url'
import { defineConfig, devices } from '@playwright/test'

const frontend = fileURLToPath(new URL('.', import.meta.url))
const backend = fileURLToPath(new URL('../backend/', import.meta.url))

export default defineConfig({
  testDir: './tests/e2e',
  use: { baseURL: 'http://127.0.0.1:15173', trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      cwd: backend,
      command: 'uv run --locked python -m app',
      url: 'http://127.0.0.1:18000/health/live',
      env: {
        APP_ENV: 'test', API_HOST: '127.0.0.1', API_PORT: '18000',
        PUBLIC_BASE_URL: 'http://127.0.0.1:15173',
        REGISTRATION_PASSPHRASE_HASH: process.env.CAREERAGENT_TEST_REGISTRATION_HASH || '',
        ...(process.env.CAREERAGENT_TEST_DATABASE_URL
          ? { DATABASE_URL: process.env.CAREERAGENT_TEST_DATABASE_URL } : {}),
        ...(process.env.CAREERAGENT_TEST_SMTP_PORT
          ? {
            SMTP_HOST: '127.0.0.1',
            SMTP_PORT: process.env.CAREERAGENT_TEST_SMTP_PORT,
            SMTP_SECURITY: 'none',
            SMTP_USER: '',
            SMTP_PASSWORD: '',
          } : {}),
      },
      timeout: 45_000,
    },
    {
      cwd: frontend,
      command: 'npm run dev -- --port 15173',
      url: 'http://127.0.0.1:15173',
      env: { CAREERAGENT_API_TARGET: 'http://127.0.0.1:18000' },
      timeout: 45_000,
    },
  ],
})

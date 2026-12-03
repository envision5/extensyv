import { defineConfig } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

const backend = path.resolve(here, '../backend')
const python = process.platform === 'win32' ? path.join(backend, '.venv/Scripts/python.exe') : path.join(backend, '.venv/bin/python')

// A fresh database per run, a mock LLM and the local bus, so the run needs no key, no model and no SwarmChat.
for (const f of fs.readdirSync(backend)) {
  if (/^e2e-.*\.db/.test(f)) {
    try { fs.rmSync(path.join(backend, f)) } catch { /* still in use: ignore */ }
  }
}
const db = `e2e-${Date.now()}.db`

export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: 'http://localhost:5273',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    viewport: { width: 1360, height: 900 },
  },
  webServer: [
    {
      // Seed Acme Corp (Alice, Bob, Carol, Dana) and the demo Extensyv into the fresh database, then serve.
      // (The spec still creates the Extensyv through the API if it is missing.)
      command: `"${python}" -m app.cli seed-demo && "${python}" -m uvicorn app.main:app --port 8100`,
      cwd: backend,
      url: 'http://127.0.0.1:8100/health',
      timeout: 90_000,
      env: {
        DB_URL: `sqlite:///${db}`, LLM_PROVIDER: 'mock', BUS: 'local',
        STEP_DELAY_SECONDS: '0.05', SCHEDULER_INTERVAL_SECONDS: '0.2',
        // one-click sign-in on the login page; the browser reaches the app through Vite on 5273
        DEV_LOGIN_ENABLED: 'true', PUBLIC_URL: 'http://localhost:5273',
      },
    },
    {
      command: 'npx vite --port 5273',
      url: 'http://localhost:5273',
      timeout: 60_000,
      env: { VITE_API_URL: 'http://127.0.0.1:8100' },
    },
  ],
})

import { expect, test, type Browser, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Design review captures: every main screen in light and dark, at 1280px and 375px, into docs/screenshots/.
// Runs after demo.spec.ts (same database, alphabetical order), so there is a deliberated Meenoe, a ledger and a card.
//   SCREENSHOTS=1 npx playwright test
const here = path.dirname(fileURLToPath(import.meta.url))
const OUT = path.resolve(here, '../../docs/screenshots')
const BASE = 'http://localhost:5273'

test.skip(!process.env.SCREENSHOTS, 'set SCREENSHOTS=1 to capture the design review screenshots')

const WIDTHS = [
  { width: 1280, height: 800, mobile: false },
  { width: 375, height: 812, mobile: true },
] as const
const THEMES = ['light', 'dark'] as const

async function context(browser: Browser, theme: string, w: (typeof WIDTHS)[number], signedIn = true) {
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: { width: w.width, height: w.height }, isMobile: w.mobile, hasTouch: w.mobile,
    colorScheme: theme as 'light' | 'dark', reducedMotion: 'reduce',
  })
  await ctx.addInitScript((t) => { try { localStorage.setItem('meenoe-theme', t) } catch { /* */ } }, theme)
  if (signedIn) {
    const r = await ctx.request.post('/auth/dev-login', { data: { email: 'alice@acme.example' } })
    expect(r.ok()).toBeTruthy()
  }
  return ctx
}

async function settle(page: Page) {
  await page.waitForLoadState('domcontentloaded')
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(700) // skeleton show-delay and data
}

for (const theme of THEMES) {
  for (const w of WIDTHS) {
    test(`screens ${theme} ${w.width}`, async ({ browser }) => {
      fs.mkdirSync(OUT, { recursive: true })
      const shot = (page: Page, name: string) => page.screenshot({ path: path.join(OUT, `ui-${name}-${theme}-${w.width}.png`) })

      const anon = await context(browser, theme, w, false)
      const login = await anon.newPage()
      await login.goto('/login')
      await expect(login.getByTestId('dev-login-alice@acme.example')).toBeVisible()
      await settle(login)
      await shot(login, 'login')
      await anon.close()

      const ctx = await context(browser, theme, w)
      const page = await ctx.newPage()
      const meenoes = await (await ctx.request.get('/api/meenoes')).json() as { id: string; title: string }[]
      const q4 = meenoes.find((m) => m.title === 'Q4 Vendor Consolidation') ?? meenoes[0]

      await page.goto('/')
      await expect(page.getByTestId('home-verdict')).toBeVisible()
      await settle(page)
      await shot(page, 'home')

      await page.goto('/meenoes?tab=all')
      await expect(page.getByTestId('meenoe-item').first()).toBeVisible()
      await settle(page)
      await shot(page, 'meenoes')

      await page.goto(`/meenoes/${q4.id}`)
      await expect(page.getByTestId('meenoe-title')).toBeVisible()
      await settle(page)
      await shot(page, 'overview')

      await page.goto(`/meenoes/${q4.id}/room`)
      await expect(page.getByTestId('thread')).toBeVisible()
      await settle(page)
      await shot(page, 'room')

      await page.goto('/inbox')
      await settle(page)
      if (w.mobile) {
        const item = page.getByTestId('inbox-item').first()
        if (await item.count()) { await shot(page, 'inbox-list'); await item.click(); await settle(page) }
      }
      await shot(page, 'inbox')

      await page.goto(`/meenoes/${q4.id}/ledger`)
      await expect(page.getByTestId('verify-result')).toContainText('Chain verified')
      await settle(page)
      await shot(page, 'ledger')

      await page.goto('/meenoes/new')
      await expect(page.getByTestId('title')).toBeVisible()
      await settle(page)
      await shot(page, 'setup')

      await ctx.close()
    })
  }
}

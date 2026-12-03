import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Design review captures: every main screen in light and dark, at 1280px and 375px, into docs/screenshots/.
// Runs after demo.spec.ts (same database, alphabetical order), so there is a deliberated Extensyv, a ledger and a card.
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
  await ctx.addInitScript((t) => { try { localStorage.setItem('extensyv-theme', t) } catch { /* */ } }, theme)
  if (signedIn) {
    const r = await ctx.request.post('/auth/dev-login', { data: { email: 'alice@acme.example' } })
    expect(r.ok()).toBeTruthy()
  }
  return ctx
}


/** Find an Extensyv by title, or create it (as Alice, through the API), start it and wait until `ready` says so. */
async function ensureExtensyv(req: APIRequestContext, title: string, body: Record<string, unknown>, ready: (id: string) => Promise<boolean>) {
  const csrf = (await (await req.get('/api/me')).json()).csrf_token as string
  const list = await (await req.get('/api/extensyvs')).json() as { id: string; title: string }[]
  let id = list.find((m) => m.title === title)?.id
  if (!id) {
    const r = await req.post('/api/extensyvs', {
      headers: { 'X-CSRF-Token': csrf },
      data: { title, start_time: new Date(Date.now() + 3600_000).toISOString(), duration_minutes: 30, invitees: [
        { user_id: 'bob', authority_level: 'consulted' }, { user_id: 'carol', authority_level: 'consulted' }], ...body },
    })
    expect(r.ok(), await r.text()).toBeTruthy()
    id = (await r.json()).id as string
    expect((await req.post(`/api/extensyvs/${id}/start`, { headers: { 'X-CSRF-Token': csrf }, data: {} })).ok()).toBeTruthy()
  }
  await expect.poll(() => ready(id!), { timeout: 120_000, intervals: [1000] }).toBeTruthy()
  return id!
}
const outcomeReady = (req: APIRequestContext) => async (id: string) =>
  ['outcome_ready', 'approved'].includes((await (await req.get(`/api/extensyvs/${id}/format`)).json()).state)

async function ensureLibraryDoc(req: APIRequestContext) {
  const docs = await (await req.get('/api/library/documents')).json() as { filename: string }[]
  if (docs.some((d) => d.filename === 'vendor-policy.md')) return
  const csrf = (await (await req.get('/api/me')).json()).csrf_token as string
  const r = await req.post('/api/library/documents', {
    headers: { 'X-CSRF-Token': csrf },
    multipart: { file: { name: 'vendor-policy.md', mimeType: 'text/markdown', buffer: Buffer.from(
      '# Vendor policy\n\nEvery vendor contract needs an exit clause and a termination notice of at most 90 days.\n' +
      'Contracts above $50k need legal sign-off. Auto-renewal clauses are not accepted.\n') } },
  })
  expect(r.ok(), await r.text()).toBeTruthy()
}
async function settle(page: Page) {
  await page.waitForLoadState('domcontentloaded')
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(700) // skeleton show-delay and data
}

for (const theme of THEMES) {
  for (const w of WIDTHS) {
    test(`screens ${theme} ${w.width}`, async ({ browser }) => {
      test.setTimeout(360_000)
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
      const extensyvs = await (await ctx.request.get('/api/extensyvs')).json() as { id: string; title: string }[]
      const q4 = extensyvs.find((m) => m.title === 'Q4 Vendor Consolidation') ?? extensyvs[0]

      await page.goto('/')
      await expect(page.getByTestId('home-verdict')).toBeVisible()
      await settle(page)
      await shot(page, 'home')

      await page.goto('/extensyvs?tab=all')
      await expect(page.getByTestId('extensyv-item').first()).toBeVisible()
      await settle(page)
      await shot(page, 'extensyvs')

      await page.goto(`/extensyvs/${q4.id}`)
      await expect(page.getByTestId('extensyv-title')).toBeVisible()
      await settle(page)
      await shot(page, 'overview')

      await page.goto(`/extensyvs/${q4.id}/room`)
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

      await page.goto(`/extensyvs/${q4.id}/ledger`)
      await expect(page.getByTestId('verify-result')).toContainText('Chain verified')
      await settle(page)
      await shot(page, 'ledger')

      await page.goto('/extensyvs/new')
      await expect(page.getByTestId('format-picker')).toBeVisible()
      await settle(page)
      await shot(page, 'setup')
      await page.getByTestId('format-prioritization').click()
      await settle(page)
      await shot(page, 'setup-format')
      await page.getByTestId('step-basics').click()
      await expect(page.getByTestId('title')).toBeVisible()
      await settle(page)
      await shot(page, 'setup-basics')

      // ---- formats, governance, documents, integrations, insights, guests
      const req = ctx.request
      const brainstorm = extensyvs.find((m) => m.title === 'Onboarding ideas')
      if (brainstorm) {
        await page.goto(`/extensyvs/${brainstorm.id}/outcome`)
        await expect(page.getByTestId('outcome-shortlist')).toBeVisible()
        await settle(page)
        await shot(page, 'outcome-brainstorm')
      }
      const prio = await ensureExtensyv(req, 'Q1 roadmap bets', {
        objective: 'Fund the bets that matter most within the budget', format: 'prioritization', effort: 'fast',
        format_config: { budget: 150000, items: [
          { id: 'search', label: 'Faster search', detail: 'Index rebuild', cost: 90000 },
          { id: 'sso', label: 'SSO for guests', cost: 40000 },
          { id: 'mobile', label: 'Mobile approvals', cost: 60000 },
          { id: 'exports', label: 'PDF minutes', cost: 15000 },
        ] },
      }, outcomeReady(req))
      await page.goto(`/extensyvs/${prio}/outcome`)
      await expect(page.getByTestId('outcome-ranking')).toBeVisible()
      await settle(page)
      await shot(page, 'outcome-prioritization')

      const gov = await ensureExtensyv(req, 'Board: office move', {
        objective: 'Decide where the team works from next year', format: 'governance', effort: 'fast',
        decisions: [{ title: 'Office for next year', description: 'Stay, move downtown, or go remote-first?', decision_type: 'vote', rule: 'majority',
          options: [{ id: 'stay', label: 'Stay in the current office', amount: 180000, term_months: 12 },
            { id: 'downtown', label: 'Move downtown', amount: 240000, term_months: 36 },
            { id: 'remote', label: 'Remote-first with a hub', amount: 90000, term_months: 12 }] }],
      }, async () => ((await (await req.get('/api/cards?status=pending')).json()) as { extensyv_title: string; payload: { vote?: boolean } }[])
        .some((c) => c.extensyv_title === 'Board: office move' && c.payload.vote))
      const card = ((await (await req.get('/api/cards?status=pending')).json()) as { id: string; extensyv_id: string }[]).find((c) => c.extensyv_id === gov)!
      await page.goto(`/inbox?item=card-${card.id}`)
      await expect(page.getByTestId('vote-panel')).toBeVisible()
      await page.getByTestId('agent-recommendation').scrollIntoViewIfNeeded()
      await settle(page)
      await shot(page, 'vote-card')

      await ensureLibraryDoc(req)
      await page.goto('/documents')
      await expect(page.getByTestId('doc-row').first()).toBeVisible()
      await settle(page)
      await shot(page, 'documents')

      await page.goto('/admin/integrations')
      await expect(page.getByTestId('provider-jira')).toBeVisible()
      await settle(page)
      await shot(page, 'integrations')

      await page.goto('/insights?tab=org')
      await expect(page.getByTestId('trust-org')).toBeVisible()
      await settle(page)
      await shot(page, 'insights')

      const partner = extensyvs.find((m) => m.title === 'Partner sync')
      if (partner) {
        await page.goto(`/extensyvs/${partner.id}`)
        await expect(page.getByTestId('guest-row').first()).toBeVisible()
        await page.getByTestId('guests').scrollIntoViewIfNeeded()
        await settle(page)
        await shot(page, 'guests')
      }

      // ---- Spanish (light theme only): the list, the ledger with a shown card, people, admin, the inbox card
      if (theme === 'light') {
        await page.evaluate((k) => localStorage.setItem(k, 'es'), 'extensyv-lang')
        await page.goto('/extensyvs?tab=all')
        await expect(page.getByTestId('extensyv-item').first()).toBeVisible()
        await expect(page.locator('html')).toHaveAttribute('lang', 'es')
        await settle(page)
        await shot(page, 'extensyvs-es')
        await page.goto(`/extensyvs/${q4.id}/ledger`)
        await expect(page.getByTestId('verify-result')).toContainText('Cadena verificada')
        const shownRow = page.getByTestId('ledger-card_shown').first()
        if (await shownRow.count()) await shownRow.getByRole('button').first().click()
        await settle(page)
        await shot(page, 'ledger-es')
        await page.goto('/people')
        await settle(page)
        await shot(page, 'people-es')
        await page.goto('/admin/members')
        await settle(page)
        await shot(page, 'admin-members-es')
        await page.goto('/inbox')
        await settle(page)
        if (w.mobile) {
          const item = page.getByTestId('inbox-item').first()
          if (await item.count()) { await item.click(); await settle(page) }
        }
        await shot(page, 'inbox-es')
        await page.goto(`/extensyvs/${prio}/outcome`)
        await expect(page.getByTestId('outcome-ranking')).toBeVisible()
        await settle(page)
        await shot(page, 'outcome-prioritization-es')
        await page.evaluate((k) => localStorage.setItem(k, 'en'), 'extensyv-lang')
      }
      await ctx.close()
    })
  }
}

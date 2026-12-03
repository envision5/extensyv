import { expect, request, test, type APIRequestContext, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

/** The clerk: the person asks the record about the card before they answer it. */
const here = path.dirname(fileURLToPath(import.meta.url))
const API = 'http://127.0.0.1:8100'
const SHOTS = path.resolve(here, '../../docs/screenshots')

/** Sign in through the development buttons, and come back to `returnTo`. */
async function signIn(page: Page, email: string, returnTo = '/') {
  await page.goto(`/login?return_to=${encodeURIComponent(returnTo)}`)
  await page.getByTestId(`dev-login-${email}`).click()
  await expect(page.getByTestId('current-user')).toBeVisible()
  await expect(page).toHaveURL((u) => u.pathname + u.search === returnTo)
}

/** An API session per person, with the CSRF token the write endpoints need. */
async function sessions(): Promise<Record<'alice' | 'bob' | 'carol', { ctx: APIRequestContext; h: Record<string, string> }>> {
  const out = {} as Record<'alice' | 'bob' | 'carol', { ctx: APIRequestContext; h: Record<string, string> }>
  for (const [who, email] of Object.entries({ alice: 'alice@acme.example', bob: 'bob@acme.example', carol: 'carol@acme.example' })) {
    const ctx = await request.newContext({ baseURL: API })
    expect((await ctx.post('/auth/dev-login', { data: { email } })).ok()).toBeTruthy()
    out[who as 'alice'] = { ctx, h: { 'X-CSRF-Token': (await (await ctx.get('/api/me')).json()).csrf_token } }
  }
  return out
}

/** The seeded "Q4 Vendor Consolidation", started, with a card waiting for Alice. */
async function startedCard() {
  const s = await sessions()
  const extensyvs = await (await s.alice.ctx.get('/api/extensyvs')).json()
  const extensyv = extensyvs.find((m: { title: string }) => m.title === 'Q4 Vendor Consolidation')
  expect(extensyv, 'seed-demo must have created the demo Extensyv').toBeTruthy()
  // Bob's mandate is the only one seed-demo leaves unlocked; the scheduler locks what is left at start, but the
  // demo starts early, so lock it here the way the demo does.
  await s.bob.ctx.post(`/api/extensyvs/${extensyv.id}/mandates/me/lock`, { headers: s.bob.h, data: {} })
  const start = await s.alice.ctx.post(`/api/extensyvs/${extensyv.id}/start`, { headers: s.alice.h, data: {} })
  expect(start.ok(), await start.text()).toBeTruthy()

  let card: { id: string } | undefined
  for (let i = 0; i < 240 && !card; i++) {
    const cards = await (await s.alice.ctx.get('/api/cards?status=pending')).json()
    card = cards.find((c: { decision_title: string }) => c.decision_title === 'Acme renewal')
    if (!card) await new Promise((r) => setTimeout(r, 250))
  }
  expect(card, 'a card should reach Alice').toBeTruthy()
  await Promise.all(Object.values(s).map((x) => x.ctx.dispose()))
  return card!
}

test('the person asks the record about a card and gets an answer with its sources', async ({ page }) => {
  await startedCard()
  await signIn(page, 'alice@acme.example', '/inbox')
  await page.getByTestId('pending-cards').getByTestId('inbox-item').filter({ hasText: 'Acme renewal' }).first().click()

  const card = page.getByTestId('card').filter({ hasText: 'Acme renewal' })
  await expect(card.getByTestId('card-ask')).toBeVisible()
  await card.getByTestId('card-ask').click()

  const panel = card.getByTestId('ask-clerk')
  await expect(panel).toBeVisible()
  await expect(panel.getByTestId('clerk-suggestion').first()).toBeVisible()
  await expect(panel.getByTestId('clerk-left')).toContainText('40')

  await panel.getByTestId('clerk-suggestion').first().click()
  await expect(panel.getByTestId('clerk-turn')).toBeVisible()
  await expect(panel.getByTestId('clerk-citations')).toContainText('card')
  await expect(panel.getByTestId('clerk-read')).toBeVisible()

  fs.mkdirSync(SHOTS, { recursive: true })
  await page.screenshot({ path: path.join(SHOTS, '7-ask-the-clerk.png') })

  // asking again keeps the thread; the card is untouched and still waiting
  await panel.getByTestId('clerk-input').fill('What does the ledger record?')
  await panel.getByTestId('clerk-send').click()
  await expect(panel.getByTestId('clerk-question')).toHaveCount(2)
  await expect(card.getByTestId('card-ask')).toHaveAttribute('aria-expanded', 'true')

  await panel.getByTestId('clerk-close').click()
  await expect(card.getByTestId('ask-clerk')).toHaveCount(0)
  await expect(card.getByTestId(/card-approve-/).first()).toBeVisible()
})

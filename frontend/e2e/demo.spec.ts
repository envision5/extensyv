import { expect, request, test, type APIRequestContext, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

const API = 'http://127.0.0.1:8100'
const SHOTS = path.resolve(here, '../../docs/screenshots')
// The people come from `python -m app.cli seed-demo` (see playwright.config.ts). The "Q4 Vendor Consolidation" Extensyv is the
// seed-demo one: Alice's and Carol's mandates are locked, Bob's is configured but not locked.
const EMAIL = { alice: 'alice@acme.example', bob: 'bob@acme.example', carol: 'carol@acme.example' }
type Person = keyof typeof EMAIL

/** Sign in through the login page's development buttons and come back to `returnTo`. */
async function signIn(page: Page, who: Person, returnTo = '/') {
  await page.goto(`/login?return_to=${encodeURIComponent(returnTo)}`)
  await page.getByTestId(`dev-login-${EMAIL[who]}`).click()
  await expect(page.getByTestId('current-user')).toBeVisible()
  await expect(page).toHaveURL((u) => u.pathname + u.search === returnTo)
}
async function signOut(page: Page) {
  await page.getByTestId('user-menu').click()
  await page.getByTestId('sign-out').click()
  await expect(page).toHaveURL(/\/login/)
}
/** Sign out and sign in as someone else, staying on the same page. */
async function asUser(page: Page, who: Person) {
  const u = new URL(page.url())
  await signOut(page)
  await signIn(page, who, u.pathname + u.search)
  await expect(page.getByTestId('current-user')).toHaveText({ alice: 'Alice Chen', bob: 'Bob Rivera', carol: 'Carol Okafor' }[who])
}

// The same scenario as backend/app/demo_data.py and `python -m app.cli seed-demo`.
const CONSTRAINTS = [
  { kind: 'approval_above', label: 'No commitment above $50k without Alice', params: { amount: 50000, approver_id: 'alice' } },
  { kind: 'required_signoff', label: 'Contracts need legal sign-off', params: { role: 'legal', applies_to: ['approval'] } },
  { kind: 'max_term_months', label: 'No term longer than 24 months', params: { max: 24 } },
]
const MANDATES: Record<Person, object> = {
  alice: { preferences: { priorities: ['cost', 'speed', 'optionality'], red_lines: [], notes: 'Budget certainty first. Optionality in Q3 matters, but it comes second.' }, rules: ['Escalate anything above $50k to me'], escalation_thresholds: { stakes_above: 50000 } },
  bob: { preferences: { priorities: ['optionality', 'cost'], red_lines: ['Never approve terms longer than 12 months'], notes: 'I care about optionality: we reorganise in Q3.' }, rules: ['never approve >12 month terms'], escalation_thresholds: { stakes_above: 100000 } },
  carol: { preferences: { priorities: ['contract risk', 'cost'], red_lines: ['No auto-renewal clauses'], notes: 'Anything we sign needs an exit path.' }, rules: ['Legal sign-off required on any contract'], escalation_thresholds: { stakes_above: 250000 } },
}
const ACME = {
  title: 'Acme renewal',
  description: "Acme's contract expires at the end of Q4. Renew with Acme or switch to Beta Corp?",
  decision_type: 'approval',
  decider_id: 'alice',
  options: [
    { id: 'acme-18', label: 'Renew Acme — 18 months @ $240k/yr', detail: "Acme's offer: 18-month term, price held at $240k/yr.", amount: 240000, term_months: 18 },
    { id: 'beta-12', label: 'Switch to Beta Corp — 12 months @ $292.8k/yr', detail: "Beta's only quote: 22% above Acme, 12-month term, migration cost not included.", amount: 292800, term_months: 12 },
  ],
}
const LOGISTICS = {
  title: 'Logistics consolidation',
  description: 'Consolidate our three carriers? Pick the arrangement for next year.',
  decision_type: 'vote',
  decider_id: 'alice',
  options: [
    { id: 'consolidate', label: 'Consolidate to LogiCo — 24 months @ $410k/yr', detail: 'Single carrier, volume discount, 24-month commitment.', amount: 410000, term_months: 24 },
    { id: 'two-carriers', label: 'Keep two carriers — 12 months @ $455k/yr', detail: 'Drop the weakest carrier, renew the other two for a year.', amount: 455000, term_months: 12 },
    { id: 'status-quo', label: 'Status quo — three carriers, month-to-month @ $480k/yr', detail: 'No change; no lock-in.', amount: 480000, term_months: 0, reversible: true },
  ],
}

/** Creates the demo Extensyv the way seed-demo does, unless the backend was seeded with it already.
 * Each person gets an API session of their own: dev sign-in sets the cookie, /api/me hands out the CSRF token. */
async function ensureDemoExtensyv() {
  const ctx: Record<Person, APIRequestContext> = {
    alice: await request.newContext({ baseURL: API }), bob: await request.newContext({ baseURL: API }), carol: await request.newContext({ baseURL: API }),
  }
  const csrf: Partial<Record<Person, string>> = {}
  for (const who of Object.keys(ctx) as Person[]) {
    expect((await ctx[who].post('/auth/dev-login', { data: { email: EMAIL[who] } })).ok()).toBeTruthy()
    csrf[who] = (await (await ctx[who].get('/api/me')).json()).csrf_token
  }
  const h = (who: Person) => ({ 'X-CSRF-Token': csrf[who]! })
  const existing = await (await ctx.alice.get('/api/extensyvs')).json()
  if (!existing.some((m: { title: string }) => m.title === 'Q4 Vendor Consolidation')) {
    const created = await ctx.alice.post('/api/extensyvs', {
      headers: h('alice'),
      data: {
        title: 'Q4 Vendor Consolidation', objective: 'Decide which vendors to consolidate', agenda: ['Acme renewal', 'Logistics consolidation'],
        constraints: CONSTRAINTS, start_time: new Date(Date.now() + 1800_000).toISOString(), duration_minutes: 30,
        invitees: [{ user_id: 'bob', authority_level: 'consulted' }, { user_id: 'carol', authority_level: 'consulted' }],
        decisions: [ACME, LOGISTICS],
      },
    })
    expect(created.ok(), await created.text()).toBeTruthy()
    const { id } = await created.json()
    for (const who of Object.keys(MANDATES) as Person[]) {
      expect((await ctx[who].put(`/api/extensyvs/${id}/mandates/me`, { headers: h(who), data: MANDATES[who] })).ok()).toBeTruthy()
    }
    for (const who of ['alice', 'carol'] as Person[]) {  // Bob locks his own in the demo
      expect((await ctx[who].post(`/api/extensyvs/${id}/mandates/me/lock`, { headers: h(who), data: {} })).ok()).toBeTruthy()
    }
  }
  await Promise.all(Object.values(ctx).map((c) => c.dispose()))
}

/** The Inbox is two-pane: pick the item on the left to show its card on the right. */
async function openInboxItem(page: Page, title: string) {
  const item = page.getByTestId('pending-cards').getByTestId('inbox-item').filter({ hasText: title }).first()
  await expect(item).toBeVisible()
  await item.click()
}

async function shot(page: Page, name: string) {
  fs.mkdirSync(SHOTS, { recursive: true })
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) })
}

test('the full loop in one browser session: setup, mandates, deliberation, intervention, card, ledger', async ({ page }) => {
  await ensureDemoExtensyv()
  // --- 0. Unauthenticated visitors land on the login page
  await page.goto('/')
  await expect(page).toHaveURL(/\/login\?return_to=%2F/)
  // --- 1. Home: Alice signs in; the seeded Extensyv is listed
  await signIn(page, 'alice')
  await expect(page.getByTestId('extensyv-item').filter({ hasText: 'Q4 Vendor Consolidation' })).toBeVisible()
  await shot(page, '1-home')

  // --- 2. Setup view: owner constraints are visible
  await page.getByTestId('extensyv-item').filter({ hasText: 'Q4 Vendor Consolidation' }).click()
  await expect(page).toHaveURL(/\/extensyvs\/[^/]+$/)
  const extensyv = { id: new URL(page.url()).pathname.split('/').pop()! }
  await expect(page.getByTestId('constraints')).toContainText('No commitment above $50k without Alice')
  await expect(page.getByTestId('constraints')).toContainText('Contracts need legal sign-off')
  await shot(page, '2-extensyv')

  // --- 3. Bob configures and locks his mandate
  await asUser(page, 'bob')
  await page.getByTestId('open-mandate').click()
  await expect(page.getByTestId('mandate-state')).toHaveText('editable')
  await expect(page.getByText('Never approve terms longer than 12 months')).toBeVisible()
  await shot(page, '3-mandate')
  await page.getByTestId('lock-mandate').click()
  await expect(page.getByTestId('mandate-state')).toHaveText('locked')

  // --- 4. Alice starts it; the Room shows agents deliberating, live
  await asUser(page, 'alice')
  await page.goto(`/extensyvs/${extensyv.id}`)
  await expect(page.getByTestId('extensyv-status')).toHaveText('locked')
  await page.getByTestId('start-now').click()
  await page.getByTestId('open-room').click()
  await expect(page.getByTestId('msg-proposal').first()).toBeVisible()
  await expect(page.getByTestId('msg-objection').first()).toBeVisible()
  await expect(page.getByTestId('card-banner')).toBeVisible()
  await shot(page, '4-room')

  // --- 5. Inbox: the agents split, so Alice gets a disagreement card with the strongest objection
  await page.getByTestId('nav-inbox').click()
  await openInboxItem(page, 'Acme renewal')
  const card = page.getByTestId('card').filter({ hasText: 'Acme renewal' })
  await expect(card).toBeVisible()
  await expect(card.getByTestId('card-factions')).toBeVisible()
  await expect(card.getByTestId('card-objection')).not.toBeEmpty()
  await shot(page, '5-card-split')

  // --- 6. Take over and give guidance, then hand back
  await card.getByTestId('card-takeover').click()
  await card.getByTestId('card-note').fill('Push for 12 months + exit clause, not 18.')
  await card.getByTestId('card-submit').click()
  await page.goto(`/extensyvs/${extensyv.id}/room`)
  await expect(page.getByTestId('decision-state')).toHaveText('Human has the floor')
  await expect(page.getByText('Push for 12 months + exit clause, not 18.').first()).toBeVisible()
  await page.getByTestId('handback').click()

  // --- 7. A recommendation card whose objection names what is NOT yet true; approval is blocked on legal
  await page.getByTestId('nav-inbox').click()
  await openInboxItem(page, 'Acme renewal')
  const rec = page.getByTestId('card').filter({ hasText: 'Acme renewal' }).filter({ hasText: 'Approve' })
  await expect(rec.getByTestId('card-objection')).toContainText('amendment')
  await expect(rec.getByTestId('card-blocker')).toContainText('legal sign-off')
  await expect(rec.getByTestId(/card-approve-/)).toBeDisabled()
  await shot(page, '6-card-recommendation')

  // --- 8. Carol signs off as legal (a constraint the runtime enforces)
  await asUser(page, 'carol')
  await page.goto(`/extensyvs/${extensyv.id}/room`)
  await page.getByTestId('signoff-legal').click()
  await expect(page.getByTestId('signed-legal')).toBeVisible()

  // --- 9. Alice objects: "12 months or walk"; the decision returns to deliberation and a revised card comes back
  await asUser(page, 'alice')
  await page.getByTestId('nav-inbox').click()
  await openInboxItem(page, 'Acme renewal')
  const first = page.getByTestId('card').filter({ hasText: 'Acme renewal' })
  await first.getByTestId('card-object').click()
  await first.getByTestId('card-note').fill('12 months or walk.')
  await first.getByTestId('card-submit').click()
  const revised = page.getByTestId('card').filter({ hasText: 'Acme renewal' }).filter({ hasText: 'walk away' })
  await expect(revised).toBeVisible()
  await expect(revised.getByTestId(/card-approve-/)).toBeEnabled()

  // --- 10. Approve
  await revised.getByTestId(/card-approve-/).click()
  await expect(revised).toContainText('Approved')
  await page.getByTestId('inbox-filter-answered').click()
  await expect(page.getByTestId('answered-cards')).toContainText('Acme renewal')

  // --- 11. Ledger: the decision, with the exact card Alice saw
  await page.goto(`/extensyvs/${extensyv.id}/ledger`)
  await page.getByTestId('ledger-decision_made').getByRole('button').click()
  const shown = page.getByTestId('ledger-decision_made').getByTestId('card')
  await expect(shown).toBeVisible()
  await expect(shown.getByTestId('card-objection')).toContainText('amendment')
  await expect(page.getByTestId('ledger-decision_made')).toContainText('walk away')
  await page.getByTestId('verify').click()
  await expect(page.getByTestId('verify-result')).toContainText('Chain verified')
  await shot(page, '7-ledger')
})

test('administration: members, SCIM token, settings, model provider, integrations, audit log; auditors only read', async ({ page }) => {
  // /admin opens on the Members tab for owners and admins
  await signIn(page, 'alice')
  await page.getByTestId('user-menu').click()
  await page.getByTestId('nav-admin').click()
  await expect(page).toHaveURL(/\/admin\/members$/)
  await expect(page.getByTestId('member-carol@acme.example')).toContainText('Carol Okafor')
  await expect(page.getByTestId('member-dana@acme.example').getByRole('combobox', { name: /Role of/ })).toHaveValue('auditor')
  // invite someone; they show up as invited
  await page.getByTestId('invite-email').fill('erin@acme.example')
  await page.getByTestId('invite-submit').click()
  await expect(page.getByTestId('member-erin@acme.example')).toContainText('invited')
  // edit functional roles
  const erin = page.getByTestId('member-erin@acme.example')
  await erin.getByRole('textbox', { name: /Functional roles of/ }).fill('finance')
  await erin.getByRole('button', { name: 'Save' }).click()
  await expect(erin.getByRole('button', { name: 'Save' })).toBeHidden()
  // a SCIM token is shown once
  await page.getByTestId('admin-tab-sso').click()
  await expect(page.getByTestId('scim-url')).toHaveText('http://localhost:5273/scim/v2')
  await page.getByLabel('New token name').fill('Okta')
  await page.getByRole('button', { name: 'Create token' }).click()
  await expect(page.getByTestId('scim-token-value')).toHaveText(/^mscim_/)
  // settings round-trip
  await page.getByTestId('admin-tab-settings').click()
  await page.getByTestId('llm-budget').fill('5000')
  await page.getByTestId('save-settings').click()
  await expect(page.getByText('Saved.')).toBeVisible()
  await page.getByTestId('admin-tab-usage').click()
  await expect(page.getByTestId('usage-budget')).toContainText('5,000')
  // own model provider and outbound integrations (no webhook is created: the backend's URL checks need DNS)
  await page.getByTestId('admin-tab-integrations').click()
  await expect(page.getByRole('heading', { name: 'Connections' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Add webhook' })).toBeVisible()
  await page.getByTestId('admin-tab-llm').click()
  await expect(page.getByRole('heading', { name: 'Model provider' })).toBeVisible()
  await expect(page.getByTestId('llm-in-use')).toContainText('Platform default')
  // the audit log has all of it, and its chain verifies
  await page.getByTestId('admin-tab-audit').click()
  await expect(page.getByTestId('audit-table')).toContainText('scim_token_created')
  await page.getByTestId('audit-verify').click()
  await expect(page.getByTestId('audit-verify-result')).toContainText('Chain verified')
  // Dana, the auditor, sees the audit log only and cannot create Extensyvs
  await signOut(page)
  await page.goto('/login')
  await page.getByTestId('dev-login-dana@acme.example').click()
  await expect(page.getByTestId('current-user')).toHaveText('Dana Ito')
  await expect(page.getByTestId('new-extensyv')).toHaveCount(0)
  await page.goto('/admin')
  await expect(page).toHaveURL(/\/admin\/audit$/)
  await expect(page.getByTestId('admin-tab-members')).toHaveCount(0)
  await expect(page.getByTestId('admin-tab-integrations')).toHaveCount(0)
  await expect(page.getByTestId('admin-tab-llm')).toHaveCount(0)
  await expect(page.getByTestId('audit-table')).toBeVisible()
})
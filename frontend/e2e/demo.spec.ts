import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

const API = 'http://127.0.0.1:8100'
const SHOTS = path.resolve(here, '../../docs/screenshots')

const USERS = [
  { id: 'alice', name: 'Alice Chen', title: 'VP Operations', roles: [] },
  { id: 'bob', name: 'Bob Rivera', title: 'Head of Procurement', roles: [] },
  { id: 'carol', name: 'Carol Okafor', title: 'General Counsel', roles: ['legal'] },
]
const CONSTRAINTS = [
  { kind: 'approval_above', label: 'No commitment above $50k without Alice', params: { amount: 50000, approver_id: 'alice' } },
  { kind: 'required_signoff', label: 'Contracts need legal sign-off', params: { role: 'legal', applies_to: ['approval'] } },
  { kind: 'max_term_months', label: 'No term longer than 24 months', params: { max: 24 } },
]
const MANDATES: Record<string, object> = {
  alice: { preferences: { priorities: ['cost', 'speed', 'optionality'], red_lines: [], notes: 'Budget certainty first.' }, rules: ['Escalate anything above $50k to me'], escalation_thresholds: { stakes_above: 50000 } },
  bob: { preferences: { priorities: ['optionality', 'cost'], red_lines: ['Never approve terms longer than 12 months'], notes: 'We reorganise in Q3.' }, rules: ['never approve >12 month terms'], escalation_thresholds: { stakes_above: 100000 } },
  carol: { preferences: { priorities: ['contract risk', 'cost'], red_lines: ['No auto-renewal clauses'], notes: 'Anything we sign needs an exit path.' }, rules: ['Legal sign-off required on any contract'], escalation_thresholds: { stakes_above: 250000 } },
}
const ACME = {
  title: 'Acme renewal',
  description: "Acme's contract expires at the end of Q4. Renew with Acme or switch to Beta Corp?",
  decision_type: 'approval',
  decider_id: 'alice',
  options: [
    { id: 'acme-18', label: 'Renew Acme — 18 months @ $240k/yr', amount: 240000, term_months: 18 },
    { id: 'beta-12', label: 'Switch to Beta Corp — 12 months @ $292.8k/yr', amount: 292800, term_months: 12 },
  ],
}

async function asUser(page: Page, id: string) {
  await page.getByTestId('user-switcher').selectOption(id)
  await expect(page.getByTestId('user-switcher')).toHaveValue(id)
}
async function shot(page: Page, name: string) {
  fs.mkdirSync(SHOTS, { recursive: true })
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) })
}

test('the full loop in one browser session: setup, mandates, deliberation, intervention, card, ledger', async ({ page, request }) => {
  // --- seed through the public API (the same path scripts/seed_demo.py uses)
  for (const u of USERS) expect((await request.post(`${API}/api/users`, { data: u })).ok()).toBeTruthy()
  const h = (id: string) => ({ 'X-User-Id': id })
  const created = await request.post(`${API}/api/meenoes`, {
    headers: h('alice'),
    data: {
      title: 'Q4 Vendor Consolidation', objective: 'Decide which vendors to consolidate', agenda: ['Acme renewal'],
      constraints: CONSTRAINTS, start_time: new Date(Date.now() + 3600_000).toISOString(), duration_minutes: 30,
      invitees: [{ user_id: 'bob', authority_level: 'consulted' }, { user_id: 'carol', authority_level: 'consulted' }],
      decisions: [ACME],
    },
  })
  expect(created.ok()).toBeTruthy()
  const meenoe = await created.json()
  for (const id of Object.keys(MANDATES)) {
    await request.put(`${API}/api/meenoes/${meenoe.id}/mandates/me`, { headers: h(id), data: MANDATES[id] })
  }
  for (const id of ['alice', 'carol']) {
    await request.post(`${API}/api/meenoes/${meenoe.id}/mandates/me/lock`, { headers: h(id) })
  }

  // --- 1. Home: the Meenoe is listed
  await page.addInitScript(() => { if (!localStorage.getItem('meenoe.user')) localStorage.setItem('meenoe.user', 'alice') })
  await page.goto('/')
  await expect(page.getByTestId('meenoe-item').filter({ hasText: 'Q4 Vendor Consolidation' })).toBeVisible()
  await shot(page, '1-home')

  // --- 2. Setup view: owner constraints are visible
  await page.getByTestId('meenoe-item').first().click()
  await expect(page.getByTestId('constraints')).toContainText('No commitment above $50k without Alice')
  await expect(page.getByTestId('constraints')).toContainText('Contracts need legal sign-off')
  await shot(page, '2-meenoe')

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
  await page.goto(`/meenoes/${meenoe.id}`)
  await expect(page.getByTestId('meenoe-status')).toHaveText('locked')
  await page.getByTestId('start-now').click()
  await page.getByTestId('open-room').click()
  await expect(page.getByTestId('msg-proposal').first()).toBeVisible()
  await expect(page.getByTestId('msg-objection').first()).toBeVisible()
  await expect(page.getByTestId('card-banner')).toBeVisible()
  await shot(page, '4-room')

  // --- 5. Inbox: the agents split, so Alice gets a disagreement card with the strongest objection
  await page.getByTestId('nav-inbox').click()
  const card = page.getByTestId('card').filter({ hasText: 'Acme renewal' })
  await expect(card).toBeVisible()
  await expect(card.getByTestId('card-factions')).toBeVisible()
  await expect(card.getByTestId('card-objection')).not.toBeEmpty()
  await shot(page, '5-card-split')

  // --- 6. Take over and give guidance, then hand back
  await card.getByTestId('card-takeover').click()
  await card.getByTestId('card-note').fill('Push for 12 months + exit clause, not 18.')
  await card.getByTestId('card-submit').click()
  await page.goto(`/meenoes/${meenoe.id}/room`)
  await expect(page.getByTestId('decision-state')).toHaveText('Human has the floor')
  await expect(page.getByText('Push for 12 months + exit clause, not 18.').first()).toBeVisible()
  await page.getByTestId('handback').click()

  // --- 7. A recommendation card whose objection names what is NOT yet true; approval is blocked on legal
  await page.getByTestId('nav-inbox').click()
  const rec = page.getByTestId('card').filter({ hasText: 'Acme renewal' }).filter({ hasText: 'Approve' })
  await expect(rec.getByTestId('card-objection')).toContainText('amendment')
  await expect(rec.getByTestId('card-blocker')).toContainText('legal sign-off')
  await expect(rec.getByTestId(/card-approve-/)).toBeDisabled()
  await shot(page, '6-card-recommendation')

  // --- 8. Carol signs off as legal (a constraint the runtime enforces)
  await asUser(page, 'carol')
  await page.goto(`/meenoes/${meenoe.id}/room`)
  await page.getByTestId('signoff-legal').click()
  await expect(page.getByText('✓ legal sign-off')).toBeVisible()

  // --- 9. Alice objects: "12 months or walk"; the decision returns to deliberation and a revised card comes back
  await asUser(page, 'alice')
  await page.getByTestId('nav-inbox').click()
  const first = page.getByTestId('card').filter({ hasText: 'Acme renewal' })
  await first.getByTestId('card-object').click()
  await first.getByTestId('card-note').fill('12 months or walk.')
  await first.getByTestId('card-submit').click()
  const revised = page.getByTestId('card').filter({ hasText: 'Acme renewal' }).filter({ hasText: 'walk away' })
  await expect(revised).toBeVisible()
  await expect(revised.getByTestId(/card-approve-/)).toBeEnabled()

  // --- 10. Approve
  await revised.getByTestId(/card-approve-/).click()
  await expect(page.getByTestId('answered-cards')).toContainText('Acme renewal')

  // --- 11. Ledger: the decision, with the exact card Alice saw
  await page.goto(`/meenoes/${meenoe.id}/ledger`)
  await page.getByTestId('ledger-decision_made').getByRole('button').click()
  const shown = page.getByTestId('ledger-decision_made').getByTestId('card')
  await expect(shown).toBeVisible()
  await expect(shown.getByTestId('card-objection')).toContainText('amendment')
  await expect(page.getByTestId('ledger-decision_made')).toContainText('walk away')
  await page.getByTestId('verify').click()
  await expect(page.getByTestId('verify-result')).toContainText('Chain intact')
  await shot(page, '7-ledger')
})

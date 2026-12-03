import { expect, test, type Page } from '@playwright/test'

// Formats, guests, integrations and translations, through the UI, against the mock LLM (see playwright.config.ts).
// Runs after demo.spec.ts and before screens.spec.ts (alphabetical order, one worker).

async function signIn(page: Page, email: string, returnTo = '/') {
  await page.goto(`/login?return_to=${encodeURIComponent(returnTo)}`)
  await page.getByTestId(`dev-login-${email}`).click()
  await expect(page.getByTestId('current-user')).toBeVisible()
}

test('a brainstorm: created in Setup, run by the agents, and its shortlist promoted to a decision', async ({ page }) => {
  await signIn(page, 'alice@acme.example')
  await page.goto('/extensyvs/new')
  // the form goes step by step: the format picker comes first
  await page.getByTestId('format-brainstorm').click()
  await page.getByTestId('effort-fast').click()
  await page.getByTestId('step-next').click()
  await page.getByTestId('title').fill('Onboarding ideas')
  await page.getByTestId('step-next').click()
  await expect(page.getByTestId('cfg-problem')).toBeVisible()
  await page.getByTestId('cfg-problem').fill('How do we cut customer onboarding time in half?')
  await page.getByTestId('step-next').click()
  await page.getByTestId('invite-bob').selectOption('consulted')
  await page.getByTestId('invite-carol').selectOption('consulted')
  await page.getByTestId('step-review').click()
  await page.getByTestId('create').click()
  await expect(page.getByTestId('extensyv-title')).toHaveText('Onboarding ideas')


  // start: the agents run the rounds; the shortlist lands on the Outcome tab
  await page.getByTestId('start-now').click()
  await page.getByTestId('tab-outcome').click()
  await expect(page.getByTestId('format-state').first()).toHaveAttribute('data-state', 'outcome_ready', { timeout: 90_000 })
  await expect(page.getByTestId('shortlist-option').first()).toBeVisible()
  await page.getByTestId('promote').click()
  await expect(page.getByTestId('promotions')).toBeVisible({ timeout: 30_000 })

  // the Room shows the format's thread with its rounds
  await page.getByTestId('open-room').click()
  await expect(page.getByTestId('thread-format')).toBeVisible()
  await expect(page.getByTestId('round-track')).toBeVisible()
})

test('a guest: invited from the Participants panel during setup and listed as active', async ({ page }) => {
  await signIn(page, 'alice@acme.example')
  await page.goto('/extensyvs/new')
  await page.getByTestId('format-status').click()
  await page.getByTestId('step-basics').click()
  await page.getByTestId('title').fill('Partner sync')
  await page.getByTestId('step-inputs').click()
  await page.getByTestId('cfg-period').fill('Week 48')
  await page.getByTestId('step-review').click()
  await page.getByTestId('create').click()
  await expect(page.getByTestId('extensyv-title')).toHaveText('Partner sync')
  await page.getByTestId('invite-guest').click()
  await page.getByTestId('guest-email').fill('pat@partner.example')
  await page.getByTestId('guest-name').fill('Pat Partner')
  await page.getByTestId('guest-send').click()
  const guest = page.getByTestId('guest-row').filter({ hasText: 'Pat Partner' })
  await expect(guest).toBeVisible()
  await expect(guest.getByTestId('guest-status')).toHaveText('Active')
  await expect(guest.getByTestId('guest-chip')).toBeVisible()
  // the guest also shows in the participants table with the chip
  await expect(page.getByTestId('participants').getByTestId('guest-chip')).toBeVisible()
})
test('integrations: providers without credentials say "Not configured" and name the variables', async ({ page }) => {
  await signIn(page, 'alice@acme.example')
  await page.getByTestId('nav-integrations').click()
  await expect(page).toHaveURL(/\/admin\/integrations$/)
  const jira = page.getByTestId('provider-jira')
  await expect(jira.getByTestId('provider-state')).toHaveText('Not configured')
  await expect(jira.getByTestId('not-configured')).toContainText('JIRA_CLIENT_ID')
  await expect(page.getByTestId('endpoints')).toContainText('/integrations/callback/')
})

test('switching the language to Spanish relabels the navigation', async ({ page }) => {
  await signIn(page, 'alice@acme.example')
  await expect(page.getByTestId('nav-action-items')).toHaveText('Action items')
  await page.getByTestId('user-menu').click()
  await page.getByTestId('lang-es').click()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('nav-action-items')).toHaveText('Tareas')
  await expect(page.locator('html')).toHaveAttribute('lang', 'es')
  // persisted in this browser
  await page.reload()
  await expect(page.getByTestId('nav-action-items')).toHaveText('Tareas')
  await page.getByTestId('user-menu').click()
  await page.getByTestId('lang-en').click()
})

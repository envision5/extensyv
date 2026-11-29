import { expect, test } from '@playwright/test'

// One scroll area: the main column. The document itself must never scroll, whatever sits at the bottom of the
// content (visually hidden labels are absolutely positioned and used to escape the column and stretch the page).
test('only the main column scrolls', async ({ browser }) => {
  const ctx = await browser.newContext({ baseURL: 'http://localhost:5273', viewport: { width: 1280, height: 720 } })
  const r = await ctx.request.post('/auth/dev-login', { data: { email: 'alice@acme.example' } })
  expect(r.ok()).toBeTruthy()
  const page = await ctx.newPage()
  await page.goto('/')
  const main = page.locator('#main')
  await expect(main).toBeVisible()
  await main.evaluate((el) => {
    const tall = document.createElement('div')
    tall.style.height = '3000px'
    const hidden = document.createElement('span')
    hidden.className = 'sr-only'
    hidden.textContent = 'bottom'
    tall.appendChild(hidden)
    el.appendChild(tall)
  })
  const m = await page.evaluate(() => ({
    doc: document.documentElement.scrollHeight, view: window.innerHeight,
  }))
  expect(m.doc).toBe(m.view)
  const inner = await main.evaluate((el) => ({ scroll: el.scrollHeight, client: el.clientHeight }))
  expect(inner.scroll).toBeGreaterThan(inner.client)
  await ctx.close()
})

// Screenshots of the live demo, signed in through dev login. Run from frontend/ so `playwright` resolves:
//   node shot-live.mjs ../docs/screenshots-live
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';

const BASE = process.env.BASE_URL || 'https://app.extensyv.com';
const OUT = process.argv[2] || '../docs/screenshots-live';
const SPACES = {
  incident: '0854a49a6a424b93b8b1a47e0b1d6a4e',
  northwind: '394904d0f26c4ab29252646e3eb17692',
};

mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });

async function shot(name, { settle = 1200 } = {}) {
  await page.waitForTimeout(settle);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: false });
  console.log('  wrote', `${name}.png`);
}

await page.goto(`${BASE}/login`, { waitUntil: 'networkidle' });
await shot('01-login');

await page.click('[data-testid="dev-login-alice@acme.example"]');
await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 30000 });
await page.waitForLoadState('networkidle');
await shot('02-home');

await page.goto(`${BASE}/extensyvs`, { waitUntil: 'networkidle' });
await shot('03-spaces');

for (const [name, id] of Object.entries(SPACES)) {
  await page.goto(`${BASE}/extensyvs/${id}`, { waitUntil: 'networkidle' });
  await shot(`04-${name}-overview`);
  await page.goto(`${BASE}/extensyvs/${id}/room`, { waitUntil: 'networkidle' });
  await shot(`05-${name}-room`, { settle: 1800 });
}

await page.goto(`${BASE}/inbox`, { waitUntil: 'networkidle' });
await shot('06-inbox', { settle: 1500 });

await browser.close();
console.log('done');

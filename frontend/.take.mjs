// Records the demo take: one continuous browser session, frames captured through the DevTools screencast with exact
// timestamps, and every scripted action logged with a wall-clock time. build.py cuts the shots from the two logs.
//
//   node .take.mjs --out ../video/raw/take1 [--dry] [--only s1,s3]
import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const argv = process.argv.slice(2)
const opt = (k, d) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : d }
const OUT = path.resolve(opt('--out', '../video/raw/take1'))
const DRY = argv.includes('--dry')
const ONLY = new Set((opt('--only', '') || '').split(',').filter(Boolean))
const UPLOAD = path.resolve('../video/upload/Usage-metering-notes-from-the-data-team.md')
fs.mkdirSync(path.join(OUT, 'frames'), { recursive: true })
for (const f of fs.readdirSync(path.join(OUT, 'frames'))) fs.unlinkSync(path.join(OUT, 'frames', f))
const log = fs.createWriteStream(path.join(OUT, 'frames.jsonl'))
const events = fs.createWriteStream(path.join(OUT, 'events.jsonl'))

const BASE = 'https://app.extensyv.com', SITE = 'https://extensyv.com'
const BILLING = opt('--space', '3b8c73b5e3054e83b990e2190628faa6'), PRICING = '6067f2a2eca144afb445518b2cbc00ee'
const W = 1440, H = 810, SCALE = 4 / 3

const now = () => Date.now() / 1000
const sleep = (s) => new Promise((r) => setTimeout(r, s * 1000))
let marks = {}
const ev = (name, extra = {}) => { events.write(JSON.stringify({ name, t: now(), ...extra }) + '\n'); if (!(name in marks)) marks[name] = now() }

// ---- each shot: how long the voice-over gives it (seconds), measured from the script's word counts (94 s in total)
const D = { s1: 11.13, s2: 12.66, s3: 19.95, s4: 9.59, s5: 4.99, s6: 3.07, s7: 7.67, s8: 2.69, s9: 6.14, s10a: 1.91, s10b: 4.61, s10c: 9.59 }
const want = (name) => ONLY.size === 0 || ONLY.has(name)

// --force-device-scale-factor renders the 1440x810 page at 1920x1080, so the screencast frames are native 1080p
const b = await chromium.launch({ args: ['--no-proxy-server', '--host-resolver-rules=MAP app.extensyv.com 3.143.214.4', '--force-device-scale-factor=1.3333333'] })
const ctx = await b.newContext({ viewport: { width: W, height: H },  locale: 'en-US' })
await ctx.addInitScript(() => {
  const CUR = '__demo_cursor'
  const install = () => {
    if (!document.body || document.getElementById(CUR)) return
    const c = document.createElement('div')
    c.id = CUR
    Object.assign(c.style, { position: 'fixed', left: '0', top: '0', width: '0', height: '0', zIndex: '2147483647', pointerEvents: 'none',
      transform: 'translate(-100px,-100px)', transition: 'transform 45ms linear', willChange: 'transform' })
    c.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24" style="width:26px;height:26px;max-width:none;position:absolute;left:-4.33px;top:-2.17px;filter:drop-shadow(0 1px 1.5px rgba(0,0,0,.35))"><path d="M4 2 L4 20.2 L8.9 15.6 L11.5 21.3 L14.3 20 L11.7 14.4 L18.2 13.9 Z" fill="#1a1a1a" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>'
    document.body.appendChild(c)
    document.addEventListener('mousemove', (e) => { c.style.transform = `translate(${e.clientX}px,${e.clientY}px)` }, true)
    document.addEventListener('mousedown', (e) => {
      const r = document.createElement('div')
      Object.assign(r.style, { position: 'fixed', left: e.clientX - 18 + 'px', top: e.clientY - 18 + 'px', width: '36px', height: '36px', borderRadius: '50%',
        border: '2px solid rgba(26,26,26,.55)', zIndex: '2147483646', pointerEvents: 'none' })
      document.body.appendChild(r)
      r.animate([{ transform: 'scale(.45)', opacity: .95 }, { transform: 'scale(2.2)', opacity: 0 }], { duration: 520, easing: 'cubic-bezier(.2,.7,.3,1)' }).onfinish = () => r.remove()
    }, true)
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install()
})
const p = await ctx.newPage()

// ---- the screencast: one JPEG per composited change, with the time it was swapped
const cdp = await ctx.newCDPSession(p)
let n = 0, pending = Promise.resolve()
cdp.on('Page.screencastFrame', (ev0) => {
  const f = `f${String(n++).padStart(6, '0')}.jpg`
  log.write(JSON.stringify({ f, t: ev0.metadata.timestamp }) + '\n')
  pending = pending.then(() => fs.promises.writeFile(path.join(OUT, 'frames', f), Buffer.from(ev0.data, 'base64')))
  cdp.send('Page.screencastFrameAck', { sessionId: ev0.sessionId }).catch(() => {})
})
await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 92, maxWidth: 1920, maxHeight: 1080, everyNthFrame: 1 })

// ---- helpers
let cx = 720, cy = 740, shotStart = 0, shotName = ''
const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2)
const paced = async (steps, each, ms) => {
  const t0 = Date.now()
  for (let i = 1; i <= steps; i++) {
    await each(i, i / steps)
    const wait = t0 + (ms * i) / steps - Date.now()
    if (wait > 0) await p.waitForTimeout(wait)
  }
}
async function glide(x, y, ms) {
  const sx = cx, sy = cy
  await paced(Math.max(4, Math.round(ms / 16)), (i, k) => p.mouse.move(sx + (x - sx) * ease(k), sy + (y - sy) * ease(k)), ms)
  cx = x; cy = y
}
const wheel = (dy, ms) => { const steps = Math.max(3, Math.round(ms / 130)); return paced(steps, () => p.mouse.wheel(0, dy / steps), ms) }
async function pos(sel, fx = 0.5, fy = 0.5) {
  const t = Date.now()
  const l = p.locator(sel).first()
  let box = await l.boundingBox({ timeout: 3000 }).catch(() => null)
  if (box && (box.y < 90 || box.y + box.height > H - 16)) { await l.scrollIntoViewIfNeeded({ timeout: 2000 }).catch(() => {}); box = await l.boundingBox({ timeout: 3000 }).catch(() => null) }
  if (!box) throw new Error(`no box for ${sel}`)
  if (process.env.TRACE) console.log(`      pos ${sel} ${Date.now() - t}ms`)
  return { x: box.x + box.width * fx, y: box.y + box.height * fy }
}
async function goTo(sel, ms, fx, fy) { const q = await pos(sel, fx, fy); last = { sel, q, t: now() }; await glide(q.x, q.y, ms) }
let last = null
async function click(sel, { ms = 420, fx, fy, name } = {}) {
  // a click straight after goTo to the same target reuses the point: a second locator query costs ~150-250 ms of the shot's clock
  const q = last && last.sel === sel && now() - last.t < 1.5 ? last.q : await pos(sel, fx, fy)
  await glide(q.x, q.y, ms)
  await p.waitForTimeout(50)
  await p.mouse.down(); await p.waitForTimeout(45); await p.mouse.up()
  ev(name ?? `click ${sel}`)
}
const begin = (name) => { ev(name); shotStart = marks[name]; shotName = name; console.log(`[${name}] ${shotStart.toFixed(3)}`) }
const late = new Set()
async function at(t) {
  const wait = shotStart + t - now()
  if (wait > 0.004) await sleep(wait)
  else if (wait < -0.3) {
    console.log(`  ! ${shotName} behind by ${(-wait).toFixed(2)}s at ${t}`)
    if (wait < -1.2) late.add(shotName)
  }
}
const open = async (url, x = 900, y = 640, ready) => {
  await p.goto(url, { waitUntil: 'networkidle', timeout: 60000 })
  // the app hydrates after networkidle: wait for the element the shot starts from, or the first locator query pays for it
  if (ready) await p.locator(ready).first().waitFor({ state: 'visible', timeout: 15000 }).catch(() => {})
  await p.waitForTimeout(450)
  await p.mouse.move(cx, cy); await p.waitForTimeout(60)
  await glide(x, y, 300)
}

try {
  // ---- before the take: sign in, clear the clerk conversation of the card, remove a document left by an earlier take
  await p.goto(`${BASE}/login`, { waitUntil: 'networkidle' })
  await p.click('[data-testid="dev-login-alice@acme.example"]')
  await p.waitForURL((u) => !u.pathname.startsWith('/login'))
  const cleared = await p.evaluate(async (BILLING) => {
    const me = await (await fetch('/api/me')).json()
    const h = { 'X-CSRF-Token': me.csrf_token }
    const out = {}
    const cards = await (await fetch('/api/cards')).json()
    const card = (Array.isArray(cards) ? cards : cards.items ?? []).find((c) => c.extensyv_id === BILLING && c.status === 'pending')
    if (card) out.ask = (await fetch(`/api/cards/${card.id}/ask`, { method: 'DELETE', headers: h })).status
    const docs = await (await fetch(`/api/extensyvs/${BILLING}/documents`)).json()
    const list = Array.isArray(docs) ? docs : docs.items ?? []
    out.docs = []
    for (const d of list) if (d.filename === 'Usage-metering-notes-from-the-data-team.md') out.docs.push((await fetch(`/api/documents/${d.id}`, { method: 'DELETE', headers: h })).status)
    out.card = card?.id
    return out
  }, BILLING)
  console.log('preflight', JSON.stringify(cleared))

  // ---- S1  mandate: position, preferences, boundaries, mandate  (0:50 - 1:01)
  if (want('s1')) {
    await open(`${BASE}/extensyvs/${BILLING}/mandate`, 700, 420, '[data-testid="mandate-state"]')
    begin('s1')
    await at(0.45); await goTo('[data-testid="mandate-state"]', 650)
    await at(2.1); await wheel(330, 1750)
    await at(3.8); await goTo('text=In order of importance', 550)
    await at(5.0); await goTo('text=Never agree to', 600)
    await at(6.2); await goTo('[data-testid="threshold"]', 550)
    await at(7.3); await wheel(480, 2200)
    await at(9.7); await glide(500, 400, 800)
    await at(D.s1)
  }

  // ---- S2  the room: the agents deliberate  (1:01 - 1:14)
  if (want('s2')) {
    // s1 now ends on the mandate, so the room is entered from the space's documents tab every time
    await open(`${BASE}/extensyvs/${BILLING}/documents`, 900, 300, '[data-testid="open-room"]')
    begin('s2')
    await at(0.1); await goTo('[data-testid="open-room"]', 450)
    await at(0.6); await click('[data-testid="open-room"]', { ms: 120 })
    await at(1.5); await glide(640, 520, 700)
    await at(2.3); await wheel(520, 2800)
    await at(5.5); await glide(760, 470, 600)
    await at(6.2); await wheel(640, 3600)
    await at(D.s2)
  }

  // ---- S3  the card: what is required, the recommendation, the alternatives, object, take over, the clerk  (1:14 - 1:34)
  if (want('s3')) {
    if (!marks.s2) await open(`${BASE}/extensyvs/${BILLING}/room`, 700, 400, 'text=Deliberation')
    begin('s3')
    await at(0.0); await goTo('[data-testid="nav-inbox"]', 400)
    await at(0.45); await click('[data-testid="nav-inbox"]', { ms: 100 })
    await at(1.2); await goTo('text=Decision card', 700)
    await at(3.8); await goTo('text=You, as decider', 450)
    await at(5.1); await goTo('[data-testid="card-recommendation"]', 450)
    await at(7.2); await wheel(700, 350)
    await at(7.65); await goTo('text=Recommended', 300)
    await at(8.4); await wheel(700, 350)
    await at(8.8); await goTo('[data-testid="card-options-menu"]', 250)
    await at(9.0); await click('[data-testid="card-options-menu"]', { ms: 80, name: 'click see-all' })
    await at(10.3); await p.keyboard.press('Escape'); ev('options closed')
    await at(10.4); await goTo('[data-testid="card-object"]', 250)
    await at(10.6); await click('[data-testid="card-object"]', { ms: 80, name: 'click object' })
    await at(11.0); await glide(1200, 640, 200)
    await at(11.2); await p.keyboard.type('Validate the 90k figure first.', { delay: 13 })
    await at(12.6); await p.keyboard.press('Escape'); ev('object form closed')
    await at(12.7); await goTo('[data-testid="card-takeover"]', 200)
    await at(12.9); await click('[data-testid="card-takeover"]', { ms: 80, name: 'click take-over' })
    await at(14.9); await p.keyboard.press('Escape'); ev('takeover form closed')
    await at(15.0); await goTo('[data-testid="card-ask"]', 250)
    await at(15.2); await click('[data-testid="card-ask"]', { ms: 80, name: 'click ask' })
    await at(15.4); await wheel(760, 380)
    await at(15.9); await glide(1200, 690, 250)
    await at(16.15); await p.keyboard.type('What if the 90k figure is wrong?', { delay: 12 })
    await at(17.2); await goTo('[data-testid="clerk-send"]', 120)
    await at(17.32); await click('[data-testid="clerk-send"]', { ms: 60, name: 'clerk sent' })
    await sleep(0.5); ev('clerk cut')
    await p.locator('[data-testid="clerk-turn"]').first().waitFor({ timeout: 120000 })
    ev('clerk answer')
    // the answer is on screen for the rest of the shot; the wait for it is cut out
    const cut = marks['clerk answer'] + 0.3 - marks['clerk cut']
    const rawEnd = marks.s3 + D.s3 + cut + 0.7
    while (now() < rawEnd) await sleep(0.1)
  }

  // ---- S4  follow-ups: poll, course, then the outcome  (1:34 - 1:43)
  if (want('s4')) {
    await open(`${BASE}/extensyvs/${PRICING}/followups`, 1150, 330, '[data-testid="new-followup"]')
    begin('s4')
    await at(0.05); await goTo('[data-testid="new-followup"]', 300)
    await at(0.35); await click('[data-testid="new-followup"]', { ms: 100, name: 'click add-activity' })
    await at(1.9); await p.keyboard.press('Escape'); ev('activity menu closed')
    await at(2.0); await wheel(300, 600)
    await at(2.8); await goTo('[data-testid="poll-result"]', 500)
    await at(4.4); await wheel(560, 650)
    await at(5.1); await goTo('[data-testid="course"]', 500)
    await at(6.7); await goTo('[data-testid="tab-overview"]', 400)
    await at(7.1); await click('[data-testid="tab-overview"]', { ms: 110, name: 'click overview' })
    await at(D.s4)
  }

  // ---- S5  the mandate holds: priorities and red lines  (1:43 - 1:48)
  if (want('s5')) {
    if (!marks.s4) await open(`${BASE}/extensyvs/${PRICING}/followups`, 1150, 330, '[data-testid="open-mandate"]')
    begin('s5')
    await at(0.0); await goTo('[data-testid="open-mandate"]', 350)
    await at(0.35); await click('[data-testid="open-mandate"]', { ms: 90, name: 'click view-mandate' })
    await at(1.4); await wheel(300, 1000)
    await at(2.6); await goTo('text=Never agree to', 600)
    await at(3.6); await goTo('text=Rules', 600)
    await at(D.s5)
  }

  // ---- S6  asked only when a decision needs you  (1:48 - 1:51)
  if (want('s6')) {
    begin('s6')
    await at(0.1); await goTo('[data-testid="nav-inbox"]', 450)
    await at(0.6); await click('[data-testid="nav-inbox"]', { ms: 120 })
    await at(1.1); await goTo('[data-testid="inbox-heading"]', 700, 0.9, 0.5)
    await at(D.s6)
  }

  // ---- S7  the conversation, then the ledger and its verification  (1:51 - 1:59)
  if (want('s7')) {
    if (!marks.s6) await open(`${BASE}/inbox`, 700, 500, '[data-testid="inbox-heading"]')
    begin('s7')
    await at(0.05); await wheel(640, 300)
    await at(0.55); await goTo('text=Read the deliberation', 250)
    await at(0.9); await click('text=Read the deliberation', { ms: 100, name: 'click read-deliberation' })
    await at(1.7); await goTo('[data-testid="tab-ledger"]', 300)
    await at(2.1); await click('[data-testid="tab-ledger"]', { ms: 100, name: 'click ledger tab' })
    await at(3.5); await goTo('[data-testid="verify"]', 350)
    await at(3.9); await click('[data-testid="verify"]', { ms: 120, name: 'click verify' })
    await at(5.3); await goTo('[data-testid="tab-documents"]', 300)
    await at(5.7); await click('[data-testid="tab-documents"]', { ms: 90, name: 'click documents tab' })
    await at(D.s7)
  }

  // ---- S8  upload a file for context  (1:59 - 2:02)
  if (want('s8')) {
    begin('s8')
    await at(0.0); await goTo('[data-testid="uploader"] button:has-text("Choose files")', 300)
    const [chooser] = await Promise.all([p.waitForEvent('filechooser'), p.click('[data-testid="uploader"] button:has-text("Choose files")')])
    await chooser.setFiles(DRY ? [] : [UPLOAD])
    ev('file chosen')
    await at(1.4); await glide(600, 640, 400)
    await at(D.s8)
  }

  // ---- S9  home: the agent represented you; the hours that came back  (2:02 - 2:08)
  if (want('s9')) {
    begin('s9')
    await at(0.0); await goTo('[data-testid="nav-home"]', 350)
    await at(0.4); await click('[data-testid="nav-home"]', { ms: 100, name: 'click home' })
    await at(1.0); await goTo('text=Did your agent represent you?', 600)
    await at(3.3); await glide(560, 560, 400)
    await at(3.9); await goTo('text=Time returned this month', 700)
    await at(D.s9)
  }

  // ---- S10  closing: home, then the site  (2:08 - 2:24)
  if (want('s10a')) {
    if (!marks.s9) await open(`${BASE}/`, 560, 560, 'text=Time returned this month')
    begin('s10a')
    await at(0.2); await glide(330, 585, 1200)
    await at(D.s10a)
  }
  if (want('s10b')) {
    await open(`${SITE}/#replace`, 720, 520)
    await p.mouse.wheel(0, -260); await p.waitForTimeout(900) // the anchor sits just under the heading: back up onto it
    begin('s10b')
    await at(0.2); await wheel(320, 4200)
    await at(D.s10b)
  }
  if (want('s10c')) {
    await p.mouse.wheel(0, -5000); await p.waitForTimeout(1200)
    begin('s10c')
    await at(0.6); await glide(720, 560, 900)
    await at(4.7); await goTo('a.btn:has-text("Cancel a meeting")', 1300)
    await at(7.3); await p.mouse.down(); await p.waitForTimeout(70); await p.mouse.up(); ev('click cancel-a-meeting')
    await at(D.s10c)
  }
} catch (e) {
  ev('error', { message: String(e?.message ?? e).slice(0, 400) })
  console.error('TAKE ERROR', e?.message ?? e)
  await p.screenshot({ path: path.join(OUT, 'error.png') }).catch(() => {})
} finally {
  await cdp.send('Page.stopScreencast').catch(() => {})
  await pending
  log.end(); events.end()
  await sleep(0.3)
  await b.close()
  console.log(`frames: ${n}`)
  console.log(`late shots: ${late.size ? [...late].join(', ') : 'none'}`)
}

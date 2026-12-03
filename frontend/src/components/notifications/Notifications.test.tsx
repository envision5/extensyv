import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { NotificationSettings } from './Notifications'
import type { AvailableChannel, NotificationChannel, NotificationsOverview } from '../../types'
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const avail = (kind: AvailableChannel['kind'], over: Partial<AvailableChannel> = {}): AvailableChannel => ({
  kind, label: kind, assurance: 'medium', can_reply: false, full_card: false, user_managed: false, configured: true, available: true, ...over,
})
const channel = (over: Partial<NotificationChannel>): NotificationChannel => ({
  id: 'c1', kind: 'whatsapp', label: 'WhatsApp', hint: '+34•••••••222', status: 'active', verified: true,
  privileges: { notify: true, reply: false, authorize: false }, priority: 0, assurance: 'medium', can_reply: true, full_card: true,
  created_at: '2030-01-01T00:00:00Z', ...over,
})
let overview: NotificationsOverview
let fetchMock: ReturnType<typeof vi.fn>
const calls = (method: string) => fetchMock.mock.calls.filter(([, init]) => init?.method === method)
const bodyOf = (call: unknown[]) => JSON.parse(String((call[1] as RequestInit).body))
beforeEach(() => {
  overview = {
    prefs: { timezone: 'UTC', quiet_hours: null, per_kind: {}, digest_at: '08:00', paused_until: null, muted_extensyvs: {}, reply_max_stakes: 'low', customized: false },
    channels: [],
    available: [avail('in_app', { assurance: 'high' }), avail('email'), avail('whatsapp', { user_managed: true, can_reply: true, full_card: true, available: false }),
      avail('sms', { user_managed: true, can_reply: true, assurance: 'low', configured: false, available: false })],
    defaults: { low: [], normal: [{ channels: ['in_app'], wait: 60 }, { channels: ['email'], wait: 240 }], high: [{ channels: ['in_app'], wait: 5 }] },
    stakes: ['low', 'medium', 'high'],
  }
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === '/api/notifications' && (init?.method ?? 'GET') === 'GET') return json(overview)
    if (path === '/api/notifications/preview') return json({ steps: [{ rung: 0, at_minute: 0, channels: ['in_app'] }, { rung: 1, at_minute: 60, channels: [], owner_notice: true }] })
    if (path === '/api/notifications/prefs') return json({ ...overview.prefs, ...JSON.parse(String(init?.body)) })
    if (path === '/api/notifications/channels' && init?.method === 'POST') return json(channel({ status: 'pending', verified: false }), 201)
    if (path.endsWith('/verify')) return json(channel({}))
    if (path.startsWith('/api/notifications/channels/') && init?.method === 'PATCH') return json(channel({ privileges: { notify: true, reply: true, authorize: false } }))
    return json({ detail: 'not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })  // Radix switches measure themselves
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })
function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><NotificationSettings /></QueryClientProvider>)
}
describe('notification settings', () => {
  it('links a phone only for channels the server is set up for, and asks for the code before anything else', async () => {
    renderIt()
    const kind = await screen.findByTestId('phone-kind')
    expect(within(kind).getAllByRole('option').map((o) => o.textContent)).toEqual(['WhatsApp'])  // sms is not configured here
    const add = screen.getByTestId('phone-add')
    expect(add).toBeDisabled()
    await userEvent.type(screen.getByTestId('phone-number'), '600111222')
    expect(add).toBeDisabled()  // no country code
    await userEvent.clear(screen.getByTestId('phone-number'))
    await userEvent.type(screen.getByTestId('phone-number'), '+34 600 111 222')
    await userEvent.click(add)
    await waitFor(() => expect(calls('POST').some(([p]) => p === '/api/notifications/channels')).toBe(true))
    expect(bodyOf(calls('POST').find(([p]) => p === '/api/notifications/channels')!)).toEqual({ kind: 'whatsapp', address: '+34 600 111 222' })
  })
  it('confirms a pending channel with the code', async () => {
    overview.channels = [channel({ status: 'pending', verified: false })]
    renderIt()
    await userEvent.type(await screen.findByTestId('channel-code'), '123456')
    await userEvent.click(screen.getByTestId('channel-verify'))
    await waitFor(() => expect(calls('POST').some(([p]) => String(p).endsWith('/verify'))).toBe(true))
    expect(bodyOf(calls('POST').find(([p]) => String(p).endsWith('/verify'))!)).toEqual({ code: '123456' })
  })
  it('lets replies be switched on, but never lets a reserved approval be approved from a linked channel', async () => {
    overview.channels = [channel({})]
    renderIt()
    const row = await screen.findByTestId('channel-whatsapp')
    const switches = within(row).getAllByRole('switch')
    expect(switches).toHaveLength(3)  // notify, reply, authorize
    expect(switches[2]).toBeDisabled()
    expect(switches[2]).toHaveAttribute('aria-checked', 'false')
    await userEvent.click(switches[1])
    await waitFor(() => expect(calls('PATCH')).toHaveLength(1))
    expect(bodyOf(calls('PATCH')[0])).toEqual({ reply: true })
  })
  it('edits the ladder, previews it, and saves it for every kind of ping', async () => {
    renderIt()
    const first = await screen.findByTestId('rung-0')
    expect(screen.getByTestId('save-ladder')).toBeDisabled()
    await userEvent.click(within(first).getByLabelText('E-mail'))  // add e-mail to step 1
    expect(screen.getByTestId('save-ladder')).toBeEnabled()
    await userEvent.click(screen.getByTestId('save-ladder'))
    await waitFor(() => expect(calls('PUT')).toHaveLength(1))
    expect(bodyOf(calls('PUT')[0]).per_kind).toEqual({ '*': { normal: [{ channels: ['in_app', 'email'], wait: 60 }, { channels: ['email'], wait: 240 }] } })
    expect(await screen.findByTestId('ladder-preview')).toHaveTextContent('tells the owner')
  })
  it('removes a step and goes back to the high-urgency default', async () => {
    renderIt()
    await userEvent.click(await screen.findByTestId('urgency-high'))
    expect(await screen.findByTestId('rung-0')).toBeInTheDocument()
    await userEvent.click(within(screen.getByTestId('rung-0')).getByRole('button', { name: 'Remove this step' }))
    expect(screen.queryByTestId('rung-0')).not.toBeInTheDocument()
    expect(screen.getByText('Only the daily digest.')).toBeInTheDocument()
  })
  it('pauses for a chosen time and shows when it ends', async () => {
    renderIt()
    await userEvent.click(await screen.findByTestId('pause-4'))
    await waitFor(() => expect(calls('PUT')).toHaveLength(1))
    const until = new Date(bodyOf(calls('PUT')[0]).paused_until).getTime()
    expect(until).toBeGreaterThan(Date.now() + 3.9 * 3600_000)
    expect(until).toBeLessThan(Date.now() + 4.1 * 3600_000)
  })
  it('saves quiet hours with the time zone', async () => {
    renderIt()
    await userEvent.click(await screen.findByTestId('quiet-switch'))
    await userEvent.click(screen.getByTestId('save-timing'))
    await waitFor(() => expect(calls('PUT')).toHaveLength(1))
    expect(bodyOf(calls('PUT')[0])).toMatchObject({ timezone: 'UTC', quiet_hours: { start: '22:00', end: '07:00' }, digest_at: '08:00', reply_max_stakes: 'low' })
  })
})

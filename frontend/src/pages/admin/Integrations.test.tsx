import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import Integrations from './Integrations'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const EVENTS = ['card_created', 'decision_made', 'decision_failed', 'meenoe_started']
const hook = (over: object) => ({
  id: 'wh1', kind: 'generic', name: 'Ops bus', url_hint: 'https://ops.acme.example/…', events: ['card_created'], active: true,
  created_by: 'alice', created_at: '2025-01-01T00:00:00Z', last_status: null, last_delivery_at: null, ...over,
})

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><Integrations /></QueryClientProvider>)
}

describe('Integrations', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  let hooks: object[]
  beforeEach(() => {
    hooks = []
    fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      if (path === '/api/org/webhooks' && init?.method === 'POST') {
        const b = JSON.parse(String(init.body))
        const w = hook({ kind: b.kind, name: b.name, events: b.events })
        hooks.push(w)
        return json({ ...w, signing_secret: 'whsec_abc123' }, 201)
      }
      if (path === '/api/org/webhooks') return json({ events: EVENTS, webhooks: hooks })
      if (path === '/api/org/webhooks/wh1/test') return json({ queued: 1 })
      if (path === '/api/org/webhooks/wh1/deliveries') {
        return json([{ id: 'd1', event: 'test', status: 'failed', attempts: 3, last_error: 'HTTP 500', created_at: '2025-01-01T00:00:00Z', sent_at: null }])
      }
      return json({ detail: 'not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('creates a generic webhook with the selected events and shows its signing secret once', async () => {
    renderPage()
    await userEvent.selectOptions(await screen.findByTestId('webhook-kind'), 'generic')
    expect(screen.getByText('Signed JSON POST to your endpoint')).toBeInTheDocument()
    await userEvent.type(screen.getByTestId('webhook-name'), 'Ops bus')
    await userEvent.type(screen.getByTestId('webhook-url'), 'https://ops.acme.example/hook')
    // defaults are card_created + decision_made; swap decision_made for decision_failed
    await userEvent.click(screen.getByLabelText('A decision was made'))
    await userEvent.click(screen.getByLabelText('A decision failed or expired'))
    await userEvent.click(screen.getByTestId('webhook-create'))

    expect(await screen.findByTestId('webhook-secret-value')).toHaveTextContent('whsec_abc123')
    expect(screen.getByText(/It will not be shown again/)).toBeInTheDocument()
    expect(screen.getByTestId('webhook-secret-created')).toHaveTextContent('X-Meenoe-Signature')
    const call = fetchMock.mock.calls.find(([p, init]) => p === '/api/org/webhooks' && init?.method === 'POST')!
    expect(JSON.parse(call[1].body)).toEqual({
      kind: 'generic', name: 'Ops bus', url: 'https://ops.acme.example/hook', events: ['card_created', 'decision_failed'],
    })
    // the list refreshes with the new webhook; the secret never comes back from it
    expect(await screen.findByTestId('webhook-wh1')).toHaveTextContent('A decision failed or expired')

    await userEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(screen.queryByTestId('webhook-secret-value')).not.toBeInTheDocument()
    expect(screen.queryByText('whsec_abc123')).not.toBeInTheDocument()
  })

  it('queues a test and shows deliveries', async () => {
    hooks = [hook({ kind: 'slack', name: '#decisions', last_status: 'failed' })]
    renderPage()
    const row = await screen.findByTestId('webhook-wh1')
    expect(row).toHaveTextContent('Slack')
    await userEvent.click(screen.getByRole('button', { name: 'Send test' }))
    expect(await screen.findByText('Test queued; it is delivered within a few seconds.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Deliveries' }))
    await waitFor(() => expect(screen.getByTestId('webhook-deliveries-wh1')).toHaveTextContent('HTTP 500'))
  })

  it('shows the server error for a rejected URL', async () => {
    fetchMock.mockImplementation(async (path: string, init?: RequestInit) => {
      if (init?.method === 'POST') return json({ detail: 'Slack URLs must start with https://hooks.slack.com/' }, 422)
      return path === '/api/org/webhooks' ? json({ events: EVENTS, webhooks: [] }) : json({}, 404)
    })
    renderPage()
    await userEvent.type(await screen.findByTestId('webhook-url'), 'https://example.com/x')
    await userEvent.click(screen.getByTestId('webhook-create'))
    expect(await screen.findByRole('alert')).toHaveTextContent('hooks.slack.com')
  })
})

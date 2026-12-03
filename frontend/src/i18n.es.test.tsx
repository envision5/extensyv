import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { LANG_KEY, setLanguage } from './i18n'
import Card from './components/Card'
import Ledger from './pages/Ledger'
import type { CardView, LedgerEvent } from './types'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const CARD_PAYLOAD: CardView['payload'] = {
  decision_id: 'd1', title: 'Acme renewal', card_type: 'recommendation', summary: 'Approve Acme at $240k.',
  recommendation: 'Approve', recommended_option_id: 'a', confidence: 0.82,
  strongest_objection: 'Locks you in for 18 months.', stakes: 'high', reversible: false, deadline: '2026-11-25T17:00:00Z',
  options: [{ id: 'approve', label: 'Approve Acme', option_id: 'a' }, { id: 'object', label: 'Object' }, { id: 'takeover', label: 'Take over' }],
  options_shown: [{ id: 'a', label: 'Acme', amount: 240000, term_months: 12 }], factions: [], escalations: [],
  convergence: { score: 0.9, reason: 'ok', converged: true }, iteration: 1,
}
const CARD: CardView = {
  id: 'c1', decision_id: 'd1', extensyv_id: 'm1', extensyv_title: 'Q4', decision_title: 'Acme renewal', user_id: 'alice',
  card_type: 'recommendation', status: 'pending', iteration: 1, shown_at: '2026-01-01T10:00:00Z', viewed_at: null,
  response: null, response_option_id: null, response_at: null, user_note: null, decision_status: 'converging',
  blockers: { a: [] }, payload: CARD_PAYLOAD,
}
const event = (seq: number, event_type: string, payload: Record<string, unknown>): LedgerEvent => ({
  id: `e${seq}`, seq, extensyv_id: 'm1', decision_id: 'd1', event_type, actor_id: 'system', actor_name: '', payload,
  hash: `${seq}`.padStart(64, 'a'), prev_hash: `${seq - 1}`.padStart(64, 'a'), created_at: '2026-01-01T10:00:00Z',
} as unknown as LedgerEvent)
const EVENTS = [
  event(1, 'decision_created', { title: 'Acme renewal', decider_id: 'alice' }),
  event(2, 'iteration_completed', { iteration: 1, converged: true, score: 0.91 }),
  event(3, 'card_shown', { card_id: 'c1', card: CARD_PAYLOAD }),
]

describe('Spanish', () => {
  beforeEach(() => {
    act(() => setLanguage('es'))
    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (path === '/api/me') {
        return json({ user: { id: 'alice', name: 'Alice Chen', title: '', email: 'alice@acme.example', status: 'active' },
          org: { id: 'acme', name: 'Acme Corp', slug: 'acme' }, membership: { role: 'owner', functional_roles: [] }, orgs: [],
          csrf_token: 'x', session: { method: 'dev', expires_at: '2030-01-01T00:00:00Z', idle_minutes: 60 } })
      }
      if (path === '/api/extensyvs/m1/ledger') return json(EVENTS)
      if (path === '/api/extensyvs/m1/ledger/verify') return json({ ok: true, events: 3, broken_at: null })
      if (path === '/api/extensyvs') return json([])
      return json({ detail: 'not found' }, 404)
    }))
  })
  afterEach(() => {
    act(() => setLanguage('en'))
    localStorage.removeItem(LANG_KEY)
    vi.unstubAllGlobals()
  })

  it('renders the decision card in Spanish', () => {
    render(<Card card={CARD} onRespond={() => {}} />)
    expect(screen.getByTestId('card-objection')).toHaveTextContent('Objeción más fuerte')
    expect(screen.getByText('Difícil de revertir')).toBeInTheDocument()
    expect(screen.getByText('Alto')).toBeInTheDocument()
    expect(screen.getByTestId('card-object')).toHaveTextContent('Objetar')
    expect(screen.getByText('12 meses')).toBeInTheDocument()
  })

  it('renders the ledger in Spanish: event labels, summaries, the chain verdict and the card as shown', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/extensyvs/m1/ledger']}>
          <Routes><Route path="/extensyvs/:id/ledger" element={<Ledger />} /></Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const shown = await screen.findByTestId('ledger-card_shown')
    expect(within(shown).getByText('Tarjeta mostrada')).toBeInTheDocument()
    expect(within(shown).getByText(/Tarjeta de recomendación: Approve Acme/)).toBeInTheDocument()
    expect(within(screen.getByTestId('ledger-iteration_completed')).getByText(/Pasada 1 · convergió \(0,91\)/)).toBeInTheDocument()
    expect(within(screen.getByTestId('ledger-decision_created')).getByText('Decisión creada')).toBeInTheDocument()
    expect(await screen.findByText('Cadena verificada')).toBeInTheDocument()
    expect(screen.getByTestId('verify-result')).toHaveTextContent('3 entradas')
    await userEvent.click(within(shown).getByRole('button', { name: 'Mostrar la entrada 3' }))
    expect(screen.getByText('La tarjeta tal como se mostró')).toBeInTheDocument()
    expect(screen.getByTestId('card-objection')).toHaveTextContent('Objeción más fuerte')
  })
})

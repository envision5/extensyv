import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { OutcomeBody, type OutcomeCtx } from './Outcome'
import { ToastProvider } from '../ui'
import type { Outcome, OutcomeKind } from '../../types'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const outcome = (kind: OutcomeKind, payload: Record<string, unknown>): Outcome => ({
  id: 'o1', extensyv_id: 'm1', kind, payload, status: 'draft', approver_id: 'alice', approved_by: null, approved_at: null,
  created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
})
const NAMES: Record<string, string> = { alice: 'Alice Chen', bob: 'Bob Rivera', carol: 'Carol Okafor' }
const ctx = (over: Partial<OutcomeCtx> = {}): OutcomeCtx => ({
  extensyvId: 'm1', me: 'alice', isOwner: true, open: true, nameOf: (u) => (u ? NAMES[u] ?? u : '—'),
  people: Object.entries(NAMES).map(([id, name]) => ({ id, name })), ...over,
})
function show(o: Outcome, c = ctx()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><MemoryRouter><ToastProvider><OutcomeBody o={o} ctx={c} /></ToastProvider></MemoryRouter></QueryClientProvider>)
}

let fetchMock: ReturnType<typeof vi.fn>
beforeEach(() => {
  fetchMock = vi.fn(async () => json({ ok: true }))
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())
const body = (i = 0) => JSON.parse(String(fetchMock.mock.calls[i][1].body))

describe('outcome renderers', () => {
  it('shortlist: options with supporters and risks, promoted to a decision', async () => {
    show(outcome('shortlist', {
      problem: 'Cut onboarding time', summary: '3 options.', supporter_names: NAMES,
      options: [
        { id: 'o-1', label: 'Self-serve setup', detail: '', idea_ids: [], supporters: ['alice', 'bob'], risks: ['Support load'] },
        { id: 'o-2', label: 'Guided calls', detail: '', idea_ids: [], supporters: ['carol'], risks: [] },
        { id: 'o-3', label: 'Templates', detail: '', idea_ids: [], supporters: [], risks: [] },
      ],
    }))
    const rows = screen.getAllByTestId('shortlist-option')
    expect(rows).toHaveLength(3)
    expect(rows[0]).toHaveTextContent('Self-serve setup')
    expect(rows[0]).toHaveTextContent('Alice Chen')
    expect(rows[0]).toHaveTextContent('Support load')
    await userEvent.click(within(rows[2]).getByRole('checkbox'))
    await userEvent.click(screen.getByTestId('promote'))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(fetchMock.mock.calls[0][0]).toBe('/api/extensyvs/m1/outcome/promote')
    expect(body()).toEqual({ option_ids: ['o-1', 'o-2'], target: 'new' })
  })

  it('shortlist: needs two options before it can be promoted', async () => {
    show(outcome('shortlist', { options: [{ id: 'o-1', label: 'Only', detail: '', idea_ids: [], supporters: [], risks: [] }] }))
    expect(screen.getByTestId('promote')).toBeDisabled()
    expect(screen.getByText('A decision needs at least two options.')).toBeInTheDocument()
  })

  it('digest: highlights, blockers with who can unblock, promotable decisions', async () => {
    show(outcome('digest', {
      summary: 'Week 47', highlights: ['Billing export shipped'], blockers: [{ text: 'Tax API key', owner_id: 'carol' }],
      decisions_needed: [{ id: 'dn-1', title: 'Move the launch?', options: ['Yes', 'No'], raised_by: 'bob' }], action_items: [], updates: [],
    }))
    expect(screen.getByText('Billing export shipped')).toBeInTheDocument()
    expect(screen.getByTestId('digest-blocker')).toHaveTextContent(/Tax API key.*Carol Okafor can unblock/)
    const dn = screen.getByTestId('decision-needed')
    expect(dn).toHaveTextContent('raised by Bob Rivera')
    await userEvent.click(within(dn).getByRole('button', { name: 'Promote to decision' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(body()).toEqual({ item_id: 'dn-1', target: 'new' })
  })

  it('ranking: ranked rows with score, cost and the funded marker against the budget', () => {
    show(outcome('ranking', {
      summary: 'Search ranks first.', budget: 100000, total_cost: 90000, remaining: 10000, funded: ['search'], decider_weight: 2,
      ranked: [
        { rank: 1, item_id: 'search', label: 'Search', cost: 90000, points: 6, mean_score: 4.5, funded: true, reasons: [] },
        { rank: 2, item_id: 'sso', label: 'SSO', cost: 40000, points: 3, mean_score: 3, funded: false, reasons: [] },
      ],
    }))
    const rows = screen.getAllByTestId('ranking-row')
    expect(rows[0]).toHaveTextContent('Search')
    expect(rows[0]).toHaveTextContent('$90,000')
    expect(rows[0]).toHaveTextContent('Funded')
    expect(rows[1]).toHaveTextContent('Not funded')
    expect(screen.getByText('$100,000')).toBeInTheDocument()
    // phones get the same items as compact stacked rows (the table is hidden below 640px)
    const items = screen.getAllByTestId('ranking-item')
    expect(items).toHaveLength(2)
    expect(items[0]).toHaveTextContent(/^1Search.*Funded.*6.*\$90,000/)
    expect(items[1]).toHaveTextContent('Not funded')
  })

  it('alignment: the owner answers a question inline; participants acknowledge', async () => {
    const o = outcome('alignment', {
      briefing: 'We move to quarterly planning.', aligned: false, open_questions: 1, open_concerns: [],
      qa: [{ question_id: 'q-1', type: 'question', raised_by: 'bob', raised_by_name: 'Bob Rivera', text: 'Who owns the roadmap?', answer: null, answered_at: null }],
      acknowledgments: [{ user_id: 'carol', name: 'Carol Okafor', status: 'disagree', note: 'Too fast', at: '2026-01-01T00:00:00Z' }],
      pending_acknowledgments: ['bob'],
    })
    show(o)
    expect(screen.getByTestId('qa-item')).toHaveTextContent('Who owns the roadmap?')
    expect(screen.getByTestId('ack-list')).toHaveTextContent('Carol Okafor')
    expect(screen.getByTestId('ack-list')).toHaveTextContent('Too fast')
    await userEvent.type(screen.getByTestId('answer-input'), 'Dana does')
    await userEvent.click(screen.getByTestId('answer-send'))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(fetchMock.mock.calls[0][0]).toBe('/api/extensyvs/m1/answers')
    expect(body()).toEqual({ question_id: 'q-1', answer: 'Dana does' })
    await userEvent.click(screen.getByRole('radio', { name: 'Disagree' }))
    expect(screen.getByTestId('ack-send')).toBeDisabled()
  })

  it('alignment: someone who is not the owner sees the open question, not the answer box', () => {
    show(outcome('alignment', { qa: [{ question_id: 'q-1', type: 'concern', raised_by: 'bob', raised_by_name: 'Bob', text: 'Budget?', answer: null, answered_at: null }], acknowledgments: [], pending_acknowledgments: [] }), ctx({ isOwner: false, me: 'bob' }))
    expect(screen.queryByTestId('answer-input')).not.toBeInTheDocument()
    expect(screen.getByText("Waiting for the owner's answer.")).toBeInTheDocument()
  })

  it('retro: three columns of themes', () => {
    show(outcome('retro', {
      period: 'Sprint 12', names: NAMES,
      themes: {
        went_well: [{ label: 'Release on time', items: ['shipped Friday'], supporters: ['alice'] }],
        went_badly: [{ label: 'Review queue', items: ['PRs waited 3 days'], supporters: ['bob', 'carol'] }],
        change: [],
      },
    }))
    expect(screen.getByTestId('retro-went_well')).toHaveTextContent('Release on time')
    expect(screen.getByTestId('retro-went_badly')).toHaveTextContent('Bob Rivera, Carol Okafor')
    expect(screen.getByTestId('retro-change')).toHaveTextContent('No themes.')
  })

  it('agenda: the shared agenda, the suggested conversation with its booking, and the notes form', async () => {
    show(outcome('agenda', {
      kind: 'feedback', topic: 'Q3 review', agenda: [{ topic: 'Goals', minutes: 10 }, { topic: 'Support', minutes: 5 }],
      suggested_minutes: 20, ground_rules: ['One topic at a time'], attendee_ids: ['alice', 'bob'], notes: [],
    }), ctx({
      ledger: [
        { id: 'l1', seq: 1, extensyv_id: 'm1', decision_id: null, event_type: 'live_meeting_requested', actor_id: 'system', actor_name: 'Extensyv', payload: { reason: 'Needs people', suggested_minutes: 20, attendee_ids: ['alice', 'bob'] }, created_at: '', hash: '', prev_hash: '' },
        { id: 'l2', seq: 2, extensyv_id: 'm1', decision_id: null, event_type: 'live_meeting_booked', actor_id: 'system', actor_name: 'Extensyv', payload: { start: '2026-03-02T10:00:00Z', url: 'https://cal.example/e1' }, created_at: '', hash: '', prev_hash: '' },
      ],
    }))
    expect(screen.getByTestId('outcome-agenda')).toHaveTextContent('Goals')
    expect(screen.getByTestId('outcome-agenda')).toHaveTextContent('15 min')
    expect(screen.getByTestId('live-booked')).toHaveTextContent('Booked for')
    await userEvent.type(screen.getByTestId('notes-text'), 'Agreed on goals.')
    await userEvent.click(screen.getByRole('button', { name: 'Add action item' }))
    await userEvent.type(screen.getByLabelText('Action item 1'), 'Send the plan')
    await userEvent.click(screen.getByTestId('notes-save'))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(fetchMock.mock.calls[0][0]).toBe('/api/extensyvs/m1/notes')
    expect(body()).toEqual({ notes: 'Agreed on goals.', action_items: [{ title: 'Send the plan', owner_id: null, due_date: null }] })
  })
})

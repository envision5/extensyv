import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { PrepWizard } from './PrepWizard'
import type { PrepQuestion, PrepSession } from '../../types'
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const q = (over: Partial<PrepQuestion>): PrepQuestion => ({ id: 'q', topic: '', text: 'A question?', type: 'text', options: [], field: 'notes', purpose: '', required: true, decision_id: '', ...over })
const base = (over: Partial<PrepSession> = {}): PrepSession => ({
  id: 's1', extensyv_id: 'm1', status: 'answering', mode: 'form', modes_used: ['form'], plan_source: 'standard', plan_note: '',
  questions: [q({ id: 'notes', type: 'notes', required: false, text: 'Anything else to read?' }), q({ id: 'priorities', type: 'rank', options: ['cost', 'speed', 'risk'], text: 'Rank what matters.' })],
  answers: {}, current: q({ id: 'notes', type: 'notes', required: false, text: 'Anything else to read?' }),
  sources: [{ id: 'extensyv', kind: 'extensyv', title: 'Vendors', included: true, always: true }, { id: 'doc:1', kind: 'document', title: 'notes.txt', included: true }],
  transcript: [], draft: null, readback: null,
  mail: { enabled: false, connected: null, can_connect: [], count: 0 }, voice: { configured: false, notice_given: false }, ...over,
})
let session: PrepSession | { status: 'none' }
let fetchMock: ReturnType<typeof vi.fn>
const calls = (method: string, part = '') => fetchMock.mock.calls.filter(([p, init]) => init?.method === method && String(p).includes(part))
const bodyOf = (c: unknown[]) => JSON.parse(String((c[1] as RequestInit).body))
beforeEach(() => {
  session = { status: 'none' }
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (path === '/api/extensyvs/m1/prep' && method === 'GET') return json(session)
    if (path === '/api/extensyvs/m1/prep' && method === 'POST') { session = base(); return json(session, 201) }
    if (path === '/api/extensyvs/m1/prep' && method === 'PATCH') {
      const b = JSON.parse(String(init?.body))
      if (b.exclude) session = { ...(session as PrepSession), sources: (session as PrepSession).sources.map((s) => ({ ...s, included: s.always || !b.exclude.includes(s.id) })) }
      return json(session)
    }
    if (path.endsWith('/prep/answer')) {
      const b = JSON.parse(String(init?.body))
      const s = session as PrepSession
      session = { ...s, answers: { ...s.answers, [b.question_id]: b.value }, current: s.questions.find((x) => x.id === 'priorities' && b.question_id !== 'priorities') ?? null }
      return json(session)
    }
    if (path.endsWith('/prep/draft') && method === 'POST') {
      session = { ...(session as PrepSession), status: 'drafted', draft: { fields: [
        { id: 'f1', field: 'priorities', value: ['cost', 'speed'], origin: 'stated', source: 'your answer', question_id: 'priorities', accepted: true },
        { id: 'f2', field: 'red_line', value: 'No auto-renewal', origin: 'inferred', source: 'your mandate in "Q3"', question_id: '', accepted: false },
        { id: 'f3', field: 'rule', value: 'Nothing goes ahead without my sign-off as legal.', origin: 'suggested', source: 'the owner requires legal sign-off', question_id: '', accepted: false }] } }
      return json(session)
    }
    if (path.endsWith('/prep/draft') && method === 'PATCH') {
      const b = JSON.parse(String(init?.body)).accept as Record<string, boolean>
      const s = session as PrepSession
      session = { ...s, draft: { fields: s.draft!.fields.map((f) => (f.id in b ? { ...f, accepted: b[f.id] } : f)) } }
      return json(session)
    }
    if (path.endsWith('/prep/readback')) {
      session = { ...(session as PrepSession), readback: { summary: 'Your agent will argue for cost first.', all_ok: false, scenarios: [
        { id: 's1', kind: 'option', prompt: 'Option A is on the table.', agent_would: 'Object.', question_id: 'term' },
        { id: 's2', kind: 'option', prompt: 'Option B is on the table.', agent_would: 'Support it.', question_id: 'priorities' }] } }
      return json(session.readback)
    }
    if (path.endsWith('/prep/marks')) {
      const b = JSON.parse(String(init?.body))
      const s = session as PrepSession
      if (!b.ok) { session = { ...s, status: 'answering', draft: null, readback: null }; return json({ ok: false, reopen_question_id: 'term', readback: null }) }
      session = { ...s, readback: { ...s.readback!, scenarios: s.readback!.scenarios.map((x) => (x.id === b.scenario_id ? { ...x, ok: true } : x)) } }
      return json({ ok: true, reopen_question_id: null, readback: session.readback })
    }
    if (path.endsWith('/prep/confirm')) { session = { ...(session as PrepSession), status: 'confirmed' }; return json({ ok: true }) }
    if (path === '/api/extensyvs/m1/prep' && method === 'DELETE') { session = { status: 'none' }; return json({ ok: true }) }
    return json({ detail: 'not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })
function renderIt(onConfirmed = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><PrepWizard extensyvId="m1" onConfirmed={onConfirmed} /></QueryClientProvider>)
  return onConfirmed
}
describe('prep wizard', () => {
  it('tells the person it is private, offers form and chat, and lets them skip it entirely', async () => {
    renderIt()
    expect(await screen.findByText(/Only you can see this conversation/)).toBeInTheDocument()
    expect(screen.getByTestId('prep-mode-form')).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByTestId('prep-skip-all'))
    expect(screen.queryByTestId('prep-wizard')).not.toBeInTheDocument()
  })
  it('walks the questions, lets the person remove a source, and drafts only when the required ones are answered', async () => {
    renderIt()
    await userEvent.click(await screen.findByTestId('prep-start'))
    expect(await screen.findByTestId('prep-question')).toHaveAttribute('data-question', 'notes')
    expect(screen.queryByTestId('prep-draft-button')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('source-doc:1'))
    await waitFor(() => expect(calls('PATCH').some((c) => bodyOf(c).exclude?.includes('doc:1'))).toBe(true))
    expect(screen.getByTestId('source-extensyv')).toBeDisabled()  // the Extensyv itself is always read
    await userEvent.click(screen.getByTestId('prep-skip'))  // "nothing else"
    const rank = await screen.findByTestId('rank')
    expect(within(rank).getAllByRole('listitem').map((li) => li.textContent?.replace(/[^a-z]/gi, ''))[0]).toContain('cost')
    await userEvent.click(within(rank).getByRole('button', { name: 'risk ↑' }))
    await userEvent.click(screen.getByTestId('prep-next'))
    await waitFor(() => expect(calls('POST', '/answer')).toHaveLength(2))
    expect(bodyOf(calls('POST', '/answer')[1])).toEqual({ question_id: 'priorities', value: ['cost', 'risk', 'speed'] })
    expect(await screen.findByTestId('prep-draft-button')).toBeInTheDocument()
  })
  it('shows where every field came from and keeps ideas from the assistant unticked until accepted', async () => {
    session = base({ status: 'drafted', answers: { notes: null, priorities: ['cost'] }, current: null })
    renderIt()
    await userEvent.click(await screen.findByTestId('prep-draft-button'))
    const draft = await screen.findByTestId('prep-draft')
    expect(within(screen.getByTestId('draft-f1')).getByRole('checkbox')).toBeChecked()
    expect(screen.getByTestId('draft-f1')).toHaveAttribute('data-origin', 'stated')
    for (const id of ['f2', 'f3']) expect(within(screen.getByTestId(`draft-${id}`)).getByRole('checkbox')).not.toBeChecked()
    expect(within(draft).getByText('Assistant\'s idea')).toBeInTheDocument()
    expect(within(draft).getByText('From something you could see')).toBeInTheDocument()
    await userEvent.click(within(screen.getByTestId('draft-f2')).getByRole('checkbox'))
    await waitFor(() => expect(bodyOf(calls('PATCH', '/draft')[0])).toEqual({ accept: { f2: true } }))
    await waitFor(() => expect(within(screen.getByTestId('draft-f2')).getByRole('checkbox')).toBeChecked())
  })
  it('will not write the mandate until every case is checked, and a wrong case goes back to its question', async () => {
    session = base({ status: 'drafted', draft: { fields: [] }, answers: { notes: null, priorities: ['cost'] }, current: null })
    const onConfirmed = renderIt()
    await userEvent.click(await screen.findByTestId('prep-readback'))
    expect(await screen.findByTestId('readback-summary')).toHaveTextContent('cost first')
    const confirm = screen.getByTestId('prep-confirm')
    expect(confirm).toBeDisabled()
    expect(screen.getByText('2 cases still to check')).toBeInTheDocument()
    await userEvent.click(within(screen.getByTestId('case-s1')).getByTestId('case-right'))
    expect(confirm).toBeDisabled()
    await userEvent.click(within(screen.getByTestId('case-s2')).getByTestId('case-right'))
    await waitFor(() => expect(screen.getByTestId('prep-confirm')).toBeEnabled())
    expect(screen.getByText(/does not lock it/)).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('prep-confirm'))
    await waitFor(() => expect(onConfirmed).toHaveBeenCalled())
    expect(await screen.findByTestId('prep-done')).toHaveTextContent('Nothing is locked until you do it')
  })
  it('goes back when a case is wrong', async () => {
    session = base({ status: 'drafted', draft: { fields: [] }, answers: { notes: null, priorities: ['cost'] }, current: null })
    renderIt()
    await userEvent.click(await screen.findByTestId('prep-readback'))
    await userEvent.click(within(await screen.findByTestId('case-s1')).getByTestId('case-wrong'))
    await waitFor(() => expect(calls('POST', '/marks').some((c) => bodyOf(c).ok === false)).toBe(true))
    expect(await screen.findByTestId('prep-wizard')).toHaveAttribute('data-step', 'questions')
  })
})

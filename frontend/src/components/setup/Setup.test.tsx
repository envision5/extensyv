import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { DescribePanel } from './DescribePanel'
import { RepeatControl, type Repeat } from './RepeatControl'
import type { SetupDraft, TemplateRow } from '../../types'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const draft = (over: Partial<SetupDraft> = {}): SetupDraft => ({
  title: 'Acme renewal', objective: 'Decide', agenda: ['Acme renewal'], format: 'decision', format_config: {}, duration_minutes: 30, start_time: null,
  decisions: [], invitees: [{ user_id: 'bob', authority_level: 'consulted' }], unmatched: ['Priya'],
  suggested_constraints: [
    { kind: 'max_amount', params: { max: 100000 }, label: 'No amount above $100,000', quote: 'No more than $100k a year', reason: 'r', suggested: true },
    { kind: 'required_signoff', params: { role: 'legal' }, label: 'Requires legal sign-off', quote: 'Legal must sign off', reason: 'r', suggested: true },
  ],
  live_recommended: false, live_reason: '', notes: ['Everyone starts as consulted.'], source: { drafted_by: 'offline' }, ...over,
})
let fetchMock: ReturnType<typeof vi.fn>
let result: SetupDraft
let templates: TemplateRow[]
const calls = (method: string, part: string) => fetchMock.mock.calls.filter(([p, init]) => (init?.method ?? 'GET') === method && String(p).includes(part))
const wrap = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

beforeEach(() => {
  result = draft()
  templates = []
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (path === '/api/setup/draft') return json(result)
    if (path === '/api/setup/templates' && method === 'GET') return json(templates)
    if (path.startsWith('/api/setup/templates/') && method === 'GET') return json(draft({ title: 'From template', unmatched: [], suggested_constraints: [] }))
    if (path === '/api/setup/recurrence/preview') {
      const b = JSON.parse(String(init?.body))
      return json({ rule: b.rule, describe: 'Every week on Monday at 09:00', next: ['2030-01-07T09:00:00+00:00', '2030-01-14T09:00:00+00:00'] })
    }
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

describe('DescribePanel', () => {
  it('sends the words, shows the draft, and applies only the limits that were ticked', async () => {
    const onApply = vi.fn()
    wrap(<DescribePanel onApply={onApply} />)
    await userEvent.type(screen.getByTestId('describe-intent'), 'Renew Acme? No more than $100k a year. Legal must sign off.')
    await userEvent.click(screen.getByTestId('describe-go'))
    await screen.findByTestId('draft-result')
    expect(JSON.parse(String((calls('POST', '/api/setup/draft')[0][1] as RequestInit).body)).intent).toContain('No more than $100k')
    expect(screen.getByTestId('draft-unmatched')).toHaveTextContent('Priya')
    expect(screen.getByTestId('draft-notes')).toHaveTextContent('Everyone starts as consulted.')
    const boxes = [screen.getByTestId('suggest-0'), screen.getByTestId('suggest-1')] as HTMLInputElement[]
    expect(boxes.map((b) => b.checked)).toEqual([false, false])  // a suggestion is not applied until it is ticked
    expect(within(screen.getByTestId('draft-suggestions')).getByText(/No more than \$100k a year/)).toBeInTheDocument()
    await userEvent.click(boxes[1])
    await userEvent.click(screen.getByTestId('draft-apply'))
    expect(onApply).toHaveBeenCalledTimes(1)
    expect(onApply.mock.calls[0][0].title).toBe('Acme renewal')
    expect([...onApply.mock.calls[0][1]]).toEqual([1])
  })

  it('does not fill anything until the owner presses the button', async () => {
    const onApply = vi.fn()
    wrap(<DescribePanel onApply={onApply} />)
    await userEvent.type(screen.getByTestId('describe-intent'), 'Something')
    await userEvent.click(screen.getByTestId('describe-go'))
    await screen.findByTestId('draft-result')
    expect(onApply).not.toHaveBeenCalled()
  })

  it('says so when a conversation is better held live, and who wrote the draft', async () => {
    result = draft({ format: 'conversation_prep', live_recommended: true, live_reason: 'It needs the people in the room.', source: { drafted_by: 'assistant' } })
    wrap(<DescribePanel onApply={vi.fn()} />)
    await userEvent.type(screen.getByTestId('describe-intent'), '1:1 with Bob about his review')
    await userEvent.click(screen.getByTestId('describe-go'))
    expect(await screen.findByTestId('live-recommended')).toHaveTextContent('It needs the people in the room.')
    expect(screen.getByText('Drafted by the assistant')).toBeInTheDocument()
  })

  it('will not draft from an empty description', () => {
    wrap(<DescribePanel onApply={vi.fn()} />)
    expect(screen.getByTestId('describe-go')).toBeDisabled()
  })

  it('starts from a template without the assistant, and without any limits', async () => {
    templates = [{ id: 't1', name: 'Vendor review', shared: true, owner_id: 'alice', mine: false, title: 'Vendors', format: 'decision', decisions: 1, invitees: 2, created_at: null }]
    const onApply = vi.fn()
    wrap(<DescribePanel onApply={onApply} />)
    const pick = await screen.findByTestId('template-pick')
    await waitFor(() => expect(pick.querySelectorAll('option').length).toBe(2))
    await userEvent.selectOptions(pick, 't1')
    await waitFor(() => expect(onApply).toHaveBeenCalled())
    expect(onApply.mock.calls[0][0].title).toBe('From template')
    expect([...onApply.mock.calls[0][1]]).toEqual([])
    expect(calls('POST', '/api/setup/draft')).toHaveLength(0)
  })
})

function Harness({ initial = null }: { initial?: Repeat | null }) {
  const [v, setV] = useState<Repeat | null>(initial)
  return <RepeatControl start={new Date(2030, 0, 7, 9, 0)} value={v} onChange={setV} />
}

describe('RepeatControl', () => {
  it('suggests the start weekday and time, previews the next times, and tells people mandates are not copied', async () => {
    wrap(<Harness />)
    expect(screen.queryByTestId('repeat-freq')).toBeNull()
    await userEvent.click(screen.getByTestId('repeat-switch'))
    expect(screen.getByTestId('repeat-time')).toHaveValue('09:00')
    expect(screen.getByTestId('repeat-day-0')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('repeat-day-1')).toHaveAttribute('aria-pressed', 'false')
    expect(await screen.findByTestId('repeat-preview')).toHaveTextContent('Every week on Monday at 09:00')
    expect(screen.getByText(/Mandates are never copied/)).toBeInTheDocument()
  })

  it('shows what is wrong and asks the server nothing while the rule is invalid', async () => {
    wrap(<Harness />)
    await userEvent.click(screen.getByTestId('repeat-switch'))
    await screen.findByTestId('repeat-preview')
    const before = calls('POST', '/api/setup/recurrence/preview').length
    await userEvent.click(screen.getByTestId('repeat-day-0'))  // no day left
    expect(await screen.findByTestId('repeat-error')).toHaveTextContent('at least one day')
    expect(screen.queryByTestId('repeat-preview')).toBeNull()
    expect(calls('POST', '/api/setup/recurrence/preview').length).toBe(before)
    await userEvent.click(screen.getByTestId('repeat-day-3'))
    await waitFor(() => expect(screen.queryByTestId('repeat-error')).toBeNull())
  })

  it('switches to monthly and asks for a day of the month', async () => {
    wrap(<Harness />)
    await userEvent.click(screen.getByTestId('repeat-switch'))
    await userEvent.selectOptions(screen.getByTestId('repeat-freq'), 'monthly')
    expect(screen.getByTestId('repeat-dom')).toHaveValue(7)
    expect(screen.queryByTestId('repeat-day-0')).toBeNull()
    await userEvent.click(screen.getByTestId('repeat-switch'))  // off again
    expect(screen.queryByTestId('repeat-freq')).toBeNull()
  })
})

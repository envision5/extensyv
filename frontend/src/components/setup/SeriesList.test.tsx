import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { SeriesList } from './SeriesList'
import type { SeriesRow } from '../../types'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const row = (over: Partial<SeriesRow> = {}): SeriesRow => ({
  id: 's1', title: 'Weekly vendor review', owner_id: 'alice', describe: 'Every week on Monday at 09:00', next_start: '2030-01-07T09:00:00+00:00',
  lead_hours: 24, active: true, last_extensyv_id: 'm9', last_error: null, format: 'decision', invitees: 2, decisions: 1,
  rule: { freq: 'weekly', interval: 1, weekdays: [0], time: '09:00', tz: 'UTC' }, ...over,
})
let rows: SeriesRow[]
let fetchMock: ReturnType<typeof vi.fn>
const calls = (method: string, part: string) => fetchMock.mock.calls.filter(([p, init]) => (init?.method ?? 'GET') === method && String(p).includes(part))
const show = () => render(<MemoryRouter><QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><SeriesList /></QueryClientProvider></MemoryRouter>)

beforeEach(() => {
  rows = [row()]
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (path === '/api/setup/series' && method === 'GET') return json(rows)
    if (path.endsWith('/pause')) { rows = [row({ active: false })]; return json(rows[0]) }
    if (path.endsWith('/resume')) { rows = [row()]; return json(rows[0]) }
    if (path.endsWith('/skip')) return json(rows[0])
    if (method === 'DELETE') { rows = []; return new Response(null, { status: 204 }) }
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

describe('SeriesList', () => {
  it('shows the rule, when the next one is created, and a link to the latest', async () => {
    show()
    const item = await screen.findByTestId('series-s1')
    expect(item).toHaveTextContent('Every week on Monday at 09:00')
    expect(item).toHaveTextContent('24 hours before')
    expect(item.querySelector('a')).toHaveAttribute('href', '/extensyvs/m9')
  })

  it('pauses, resumes and skips', async () => {
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Pause' }))
    expect(await screen.findByText('Paused')).toBeInTheDocument()
    expect(screen.queryByTestId('series-skip-s1')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Resume' }))
    await userEvent.click(await screen.findByTestId('series-skip-s1'))
    await waitFor(() => expect(calls('POST', '/series/s1/skip')).toHaveLength(1))
    expect(calls('POST', '/series/s1/pause')).toHaveLength(1)
  })

  it('stops repeating only after a second click, and says what stays', async () => {
    show()
    await userEvent.click(await screen.findByTestId('series-remove-s1'))
    expect(calls('DELETE', '/series/s1')).toHaveLength(0)
    const confirm = screen.getByTestId('series-confirm-s1')
    expect(confirm).toHaveTextContent('Existing Extensyv spaces stay')
    await userEvent.click(confirm)
    await waitFor(() => expect(calls('DELETE', '/series/s1')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByTestId('series-list')).toBeNull())
  })

  it('flags a series whose last attempt failed', async () => {
    rows = [row({ last_error: 'Invalid: format' })]
    show()
    expect(await screen.findByText('Last attempt failed')).toBeInTheDocument()
  })
})

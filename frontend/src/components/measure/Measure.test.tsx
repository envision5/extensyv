import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ShadowPanel } from './ShadowPanel'
import { TypeInsightsPanel } from './TypeInsights'
import type { ShadowComparison, TypeInsights } from '../../types'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const wrap = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)
let fetchMock: ReturnType<typeof vi.fn>
const calls = (method: string, part: string) => fetchMock.mock.calls.filter(([p, init]) => (init?.method ?? 'GET') === method && String(p).includes(part))

const decision = { id: 'd1', title: 'Renew?', decider_id: 'alice', options: [{ id: 'a', label: 'Renew Acme' }, { id: 'b', label: 'Switch to Globex' }] }
const cmp = (over: Partial<ShadowComparison> = {}): ShadowComparison => ({
  decision_id: 'd1', title: 'Renew?', recorded: false, real_option_id: null, recorded_before_card: null, card_kind: null,
  recommended_option_id: null, matched: null, ...over,
})

describe('ShadowPanel', () => {
  let comparisons: ShadowComparison[]
  beforeEach(() => {
    comparisons = [cmp()]
    fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (path === '/api/extensyvs/m1/shadow' && method === 'GET') return json({ shadow: true, comparisons })
      if (path === '/api/extensyvs/m1/decisions') return json([decision])
      if (path === '/api/extensyvs/m1/shadow/d1' && method === 'POST') {
        const b = JSON.parse(String(init?.body))
        comparisons = [cmp({ recorded: true, real_option_id: b.real_option_id, recorded_before_card: true })]
        return json(comparisons[0], 201)
      }
      return json({}, 404)
    })
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => vi.unstubAllGlobals())

  it('reminds that nothing is acted on and lets the owner write the real outcome down once', async () => {
    wrap(<ShadowPanel extensyvId="m1" isOwner me="alice" />)
    expect(await screen.findByText(/Nothing it produces is acted on/)).toBeInTheDocument()
    const row = await screen.findByTestId('shadow-row-d1')
    expect(within(row).getByTestId('shadow-state')).toHaveTextContent('Real outcome not recorded')
    expect(within(row).getByTestId('shadow-record')).toBeDisabled()
    await userEvent.selectOptions(within(row).getByTestId('shadow-pick'), 'b')
    await userEvent.click(within(row).getByTestId('shadow-record'))
    await waitFor(() => expect(calls('POST', '/shadow/d1')).toHaveLength(1))
    expect(JSON.parse(String((calls('POST', '/shadow/d1')[0][1] as RequestInit).body))).toEqual({ real_option_id: 'b' })
    expect(await screen.findByText(/The real meeting decided: Switch to Globex/)).toBeInTheDocument()
    expect(screen.getByText(/Written down before the card existed/)).toBeInTheDocument()
    expect(screen.queryByTestId('shadow-record')).toBeNull()  // once only
  })

  it('records "none of these options" as an empty outcome', async () => {
    wrap(<ShadowPanel extensyvId="m1" isOwner me="alice" />)
    const row = await screen.findByTestId('shadow-row-d1')
    await userEvent.selectOptions(within(row).getByTestId('shadow-pick'), '__none__')
    await userEvent.click(within(row).getByTestId('shadow-record'))
    await waitFor(() => expect(calls('POST', '/shadow/d1')).toHaveLength(1))
    expect(JSON.parse(String((calls('POST', '/shadow/d1')[0][1] as RequestInit).body))).toEqual({ real_option_id: null })
    expect(await screen.findByText(/The real meeting decided: None of these options/)).toBeInTheDocument()
  })

  it('shows a participant who cannot record only that the owner will', async () => {
    wrap(<ShadowPanel extensyvId="m1" isOwner={false} me="bob" />)
    const row = await screen.findByTestId('shadow-row-d1')
    expect(within(row).queryByTestId('shadow-record')).toBeNull()
    expect(within(row).getByText(/owner or the decider writes down/)).toBeInTheDocument()
  })

  it('says when the card matched, differed, or was split', async () => {
    comparisons = [cmp({ recorded: true, real_option_id: 'a', recorded_before_card: false, card_kind: 'recommendation', recommended_option_id: 'b', matched: false })]
    wrap(<ShadowPanel extensyvId="m1" isOwner me="alice" />)
    const row = await screen.findByTestId('shadow-row-d1')
    expect(within(row).getByTestId('shadow-state')).toHaveTextContent('The card differed')
    expect(within(row).getByText(/The card recommended: Switch to Globex/)).toBeInTheDocument()
    expect(within(row).getByText(/may have influenced it/)).toBeInTheDocument()
  })
})

describe('TypeInsightsPanel', () => {
  const data: TypeInsights = {
    min_evidence: 5,
    types: [
      { format: 'decision', extensyvs: 8, closed: 6, needed: 5, measured: true, decided: 6, agreement_rate: 0.75, recommendation_share: 0.8,
        minutes_returned: 360, flows: { started: 4, done: 3, completion_rate: 0.75 },
        ping_response: [{ channel: 'whatsapp', answered: 4, median_minutes: 12 }, { channel: 'app', answered: 2, median_minutes: null }],
        shadow: { extensyvs: 2, compared: 1, needed: 5, measured: false } },
      { format: 'governance', extensyvs: 1, closed: 2, needed: 5, measured: false, shadow: { extensyvs: 0, compared: 0, needed: 5, measured: false } },
    ],
  }
  beforeEach(() => {
    fetchMock = vi.fn(async () => json(data))
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => vi.unstubAllGlobals())

  it('shows the rates of a measured type and says which channel answers slowly or too rarely to say', async () => {
    wrap(<TypeInsightsPanel />)
    const row = await screen.findByTestId('type-decision')
    expect(row).toHaveTextContent('75%')
    expect(row).toHaveTextContent('20% ended in a split card')
    expect(row).toHaveTextContent('6 h')
    expect(row).toHaveTextContent('75% (3/4)')
    expect(row).toHaveTextContent('WhatsApp: 12 min')
    expect(row).toHaveTextContent('2 answers, too few to report')
    expect(within(row).getByTestId('shadow-decision')).toHaveTextContent('1 of 5 comparisons so far, not yet measured')
  })

  it('says how many decisions rested on written mandates, and what to do when the share is low, without overclaiming', async () => {
    const withMandates = (m: { decisions: number; recorded: number; all_written: number; share: number | null }): TypeInsights => ({
      ...data, types: [{ ...data.types[0], mandates: m }, data.types[1]],
    })
    for (const [m, check] of [
      [{ decisions: 6, recorded: 6, all_written: 5, share: 0.833 }, (row: HTMLElement) => {
        expect(row).toHaveTextContent('5 of 6 decisions rested on mandates every participant wrote.')
        expect(row).not.toHaveTextContent('Where the share is low')  // a high share gets no warning
      }],
      [{ decisions: 6, recorded: 4, all_written: 1, share: 0.25 }, (row: HTMLElement) => {
        expect(row).toHaveTextContent('1 of 4 decisions rested on mandates every participant wrote.')
        expect(row).toHaveTextContent('2 older decisions did not record this and are not counted.')
        expect(row).toHaveTextContent('Where the share is low, read the line under the agreement figure')
        expect(row).not.toHaveTextContent('mostly defaults agreeing')  // no claim about cards it has not looked at
      }],
      [{ decisions: 3, recorded: 0, all_written: 0, share: null }, (row: HTMLElement) => {  // every card is older: say so, give no share
        expect(within(row).getByTestId('mandates-decision')).toHaveTextContent('3 older decisions did not record this and are not counted.')
        expect(row).not.toHaveTextContent('rested on mandates every participant wrote')
        expect(row).not.toHaveTextContent('Where the share is low')
      }],
    ] as const) {
      fetchMock = vi.fn(async () => json(withMandates(m)))
      vi.stubGlobal('fetch', fetchMock)
      const { unmount } = wrap(<TypeInsightsPanel />)
      check(await screen.findByTestId('type-decision'))
      unmount()
    }
  })
  it('shows "not yet measured" and no rates for a type without enough closed decisions', async () => {
    wrap(<TypeInsightsPanel />)
    const row = await screen.findByTestId('type-governance')
    expect(within(row).getByTestId('not-yet')).toHaveTextContent('Not yet measured: 2 of 5 closed decisions so far.')
    expect(row).not.toHaveTextContent('%')
  })
})

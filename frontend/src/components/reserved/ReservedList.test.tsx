import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MyReservedList, OrgReservedList } from './ReservedList'
import type { ReservedClass, ReservedView } from '../../types'
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const cls = (id: string, over: Partial<ReservedClass> = {}): ReservedClass => ({
  id, label: id, description: '', modes: ['human_does'], state: 'org', on: true, floor: false, removable_by_me: false,
  personal_entry_id: null, org_relaxed: false, org_relax_entry_id: null, ...over,
})
let view: ReservedView
let fetchMock: ReturnType<typeof vi.fn>
function renderWith(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
}
const calls = (method: string) => fetchMock.mock.calls.filter(([, init]) => init?.method === method)
beforeEach(() => {
  view = {
    classes: [
      cls('decide', { state: 'floor', floor: true }),
      cls('sign_document'),
      cls('delete_data', { state: 'relaxed', on: false, org_relaxed: true, org_relax_entry_id: 'relax1' }),
      cls('grant_access', { state: 'personal', removable_by_me: true, personal_entry_id: 'mine1' }),
    ],
    my_rules: [{ id: 'r1', text: 'Never commit us to exclusivity' }],
    org_rules: [],
  }
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === '/api/reserved') return json(view)
    if (path.startsWith('/api/reserved/')) return json({ id: 'x' }, init?.method === 'POST' ? 201 : 200)
    return json({ detail: 'not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })
describe('my reserved list', () => {
  it('shows the floor as always on, and offers removal only for what the person added', async () => {
    renderWith(<MyReservedList />)
    const floor = await screen.findByTestId('reserved-decide')
    expect(within(floor).getByText('Always')).toBeInTheDocument()
    expect(within(floor).queryByRole('button')).not.toBeInTheDocument()
    expect(within(screen.getByTestId('reserved-sign_document')).queryByRole('button')).not.toBeInTheDocument()
    await userEvent.click(within(screen.getByTestId('reserved-grant_access')).getByRole('button', { name: 'Remove' }))
    expect(calls('DELETE').map(([p]) => p)).toEqual(['/api/reserved/mine/mine1'])
  })
  it('lets the person keep for themselves a class the organization turned off', async () => {
    renderWith(<MyReservedList />)
    await userEvent.click(within(await screen.findByTestId('reserved-delete_data')).getByRole('button', { name: 'Keep for me' }))
    expect(JSON.parse(String(calls('POST')[0][1].body))).toEqual({ class_id: 'delete_data' })
  })
  it('lists rules as judged and adds a new one', async () => {
    renderWith(<MyReservedList />)
    const rules = await screen.findByTestId('reserved-rules')
    expect(within(rules).getByText('Never commit us to exclusivity')).toBeInTheDocument()
    expect(within(rules).getByText('Judged')).toBeInTheDocument()
    await userEvent.type(screen.getByTestId('reserved-rule-input'), 'Ask me about pricing')
    await userEvent.click(screen.getByTestId('reserved-rule-add'))
    expect(JSON.parse(String(calls('POST')[0][1].body))).toEqual({ rule: 'Ask me about pricing' })
  })
})
describe('organization reserved list', () => {
  it('cannot switch off a floor class, and relaxes or reinstates the others', async () => {
    renderWith(<OrgReservedList />)
    const floor = await screen.findByTestId('org-reserved-decide')
    expect(within(floor).getByRole('switch')).toBeDisabled()
    await userEvent.click(within(screen.getByTestId('org-reserved-sign_document')).getByRole('switch'))
    expect(JSON.parse(String(calls('POST')[0][1].body))).toEqual({ relax_class_id: 'sign_document' })
    await userEvent.click(within(screen.getByTestId('org-reserved-delete_data')).getByRole('switch'))
    expect(calls('DELETE').map(([p]) => p)).toEqual(['/api/reserved/org/relax1'])
  })
})

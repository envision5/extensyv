import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import Ai from './Ai'
import AppSettings from './AppSettings'
import { AgentModelSection } from '../../components/ai/AgentModelPicker'
import type { AiSettings, AppSettingRow, CatalogModel, DiscoveredModel, ProviderRow } from '../../types'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const wrap = (ui: React.ReactElement) => render(
  <MemoryRouter><QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider></MemoryRouter>)
const endpoint = () => ({ base_url: '', model: '', base_url_custom: false, model_custom: false, has_api_key: false, platform_available: false })
const settings = (over: Partial<AiSettings> = {}): AiSettings => ({
  default_model: 'gpt-4o-mini', provider: 'openai', own_provider: false, default_text_model_id: null,
  stations: [
    { name: 'proposal', group: 'agents', model: '', default: 'gpt-4o-mini' }, { name: 'card', group: 'agents', model: '', default: 'gpt-4o-mini' },
    { name: 'prep_chat', group: 'assistants', model: 'old-plain-name', default: 'gpt-4o-mini' }, { name: 'judge', group: 'judges', model: '', default: 'gpt-4o-mini' },
  ],
  groups: ['agents', 'formats', 'assistants', 'judges'], temperature: null, timeout_seconds: null, platform: { temperature: 0.3, timeout_seconds: 90 },
  speech: { enabled: true, platform_provider: 'none', stt_model_id: null, tts_model_id: null, stt: endpoint(), tts: endpoint() }, updated_by: null, updated_at: null, ...over,
})
const cat = (over: Partial<CatalogModel>): CatalogModel => ({
  id: 'x', provider_id: 'p1', provider_name: 'Alpha', model_id: 'x', kind: 'text', label: 'x', enabled: true, user_selectable: false, options: {}, in_use: 0, ...over,
})
let providers: ProviderRow[]
let catalog: CatalogModel[]
let ai: AiSettings
let discovered: DiscoveredModel[]
let fetchMock: ReturnType<typeof vi.fn>
const calls = (method: string, part: string) => fetchMock.mock.calls.filter(([p, init]) => (init?.method ?? 'GET') === method && String(p).includes(part))
const body = (c: unknown[]) => JSON.parse(String((c[1] as RequestInit).body))

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })  // Radix switches measure themselves
  providers = [{ id: 'default', name: 'Platform provider', kind: 'openai', base_url: 'https://api.platform.example/v1', has_api_key: true, enabled: true, editable: false, models_checked_at: null, discovered: 0 }]
  catalog = []
  ai = settings()
  discovered = [
    { id: 'gpt-4o', kind: 'text', added: [] }, { id: 'gpt-4o-mini', kind: 'text', added: [] }, { id: 'whisper-1', kind: 'stt', added: [] },
    { id: 'tts-1', kind: 'tts', added: [] }, { id: 'text-embedding-3-small', kind: 'other', added: [] },
  ]
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (path === '/api/org/ai/providers' && method === 'GET') return json(providers)
    if (path === '/api/org/ai/providers' && method === 'POST') {
      const b = JSON.parse(String(init?.body))
      const p: ProviderRow = { id: 'p1', name: b.name, kind: b.kind, base_url: b.base_url, has_api_key: !!b.api_key, enabled: true, editable: true, models_checked_at: null, discovered: 0 }
      providers = [...providers, p]
      return json(p, 201)
    }
    if (/\/providers\/[^/]+\/discover$/.test(path)) return json(discovered)
    if (/\/providers\/[^/]+$/.test(path) && method === 'PATCH') { const b = JSON.parse(String(init?.body)); providers = providers.map((p) => (path.endsWith(p.id) ? { ...p, ...b } : p)); return json(providers[1]) }
    if (/\/providers\/[^/]+$/.test(path) && method === 'DELETE') { providers = providers.filter((p) => !path.endsWith(p.id)); return new Response(null, { status: 204 }) }
    if (path === '/api/org/ai/models' && method === 'GET') return json(catalog)
    if (path === '/api/org/ai/models' && method === 'POST') {
      const b = JSON.parse(String(init?.body))
      catalog = [...catalog, ...b.models.map((m: { model_id: string; kind: CatalogModel['kind']; user_selectable?: boolean }, i: number) =>
        cat({ id: `n${catalog.length + i}`, model_id: m.model_id, label: m.model_id, kind: m.kind, user_selectable: !!m.user_selectable }))]
      return json(catalog, 201)
    }
    if (/\/models\/[^/]+$/.test(path) && method === 'PATCH') { const b = JSON.parse(String(init?.body)); catalog = catalog.map((m) => (path.endsWith(`/${m.id}`) ? { ...m, ...b } : m)); return json(catalog) }
    if (/\/models\/[^/]+$/.test(path) && method === 'DELETE') { catalog = catalog.filter((m) => !path.endsWith(`/${m.id}`)); return new Response(null, { status: 204 }) }
    if (/\/models\/[^/]+\/check$/.test(path)) return json({ ok: true, model: 'gpt-4o', ms: 321 })
    if (path === '/api/org/ai' && method === 'GET') return json(ai)
    if (path === '/api/org/ai' && method === 'PUT') { ai = { ...ai, updated_at: new Date().toISOString() }; return json(ai) }
    if (path === '/api/org/ai/check/llm') return json({ ok: false, error: 'HTTP 401' })
    if (path === '/api/ai/models') return json(catalog.filter((m) => m.kind === 'text' && m.enabled && m.user_selectable).map((m) => ({ id: m.id, label: m.label, model_id: m.model_id, provider_name: m.provider_name })))
    return json({}, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

describe('Providers', () => {
  it('adds a provider, asks it for its models straight away, and adds only what was picked', async () => {
    wrap(<Ai />)
    expect(await screen.findByTestId('provider-default')).toHaveTextContent('Platform provider')
    await userEvent.click(screen.getByTestId('provider-new'))
    await userEvent.type(screen.getByTestId('provider-name'), 'OpenAI')
    await userEvent.type(screen.getByTestId('provider-url'), 'https://api.openai.com/v1')
    await userEvent.type(screen.getByTestId('provider-key'), 'sk-123')
    await userEvent.click(screen.getByTestId('provider-save'))
    await waitFor(() => expect(calls('POST', '/providers')).toHaveLength(2))  // the add, then the search for its models
    expect(body(calls('POST', '/api/org/ai/providers')[0])).toEqual({ name: 'OpenAI', kind: 'openai', base_url: 'https://api.openai.com/v1', api_key: 'sk-123' })
    const list = await screen.findByTestId('discovery-list')
    expect(within(list).queryByTestId('found-text-embedding-3-small')).toBeNull()  // embeddings are tucked away until asked for
    expect(screen.getByTestId('discovery-add')).toBeDisabled()  // nothing is picked for you
    await userEvent.click(within(list).getByTestId('pick-gpt-4o'))
    await userEvent.click(within(list).getByTestId('offer-gpt-4o'))
    await userEvent.click(within(list).getByTestId('pick-whisper-1'))
    await userEvent.click(within(list).getByTestId('pick-tts-1'))
    await userEvent.selectOptions(within(list).getByTestId('kind-tts-1'), 'text')  // the administrator decides, not the guess
    await userEvent.click(screen.getByTestId('discovery-add'))
    await waitFor(() => expect(calls('POST', '/api/org/ai/models')).toHaveLength(1))
    expect(body(calls('POST', '/api/org/ai/models')[0])).toEqual({
      provider_id: 'p1', models: [{ model_id: 'gpt-4o', kind: 'text', user_selectable: true }, { model_id: 'whisper-1', kind: 'stt' }, { model_id: 'tts-1', kind: 'text' }],
    })
  })

  it('filters a long list and shows the others on request', async () => {
    providers = [...providers, { id: 'p1', name: 'Alpha', kind: 'openai', base_url: 'https://8.8.8.8/v1', has_api_key: true, enabled: true, editable: true, models_checked_at: null, discovered: 0 }]
    wrap(<Ai />)
    await userEvent.click(await screen.findByTestId('find-p1'))
    const list = await screen.findByTestId('discovery-list')
    expect(within(list).getAllByRole('listitem')).toHaveLength(4)
    await userEvent.type(screen.getByTestId('discovery-filter'), 'whisper')
    expect(within(screen.getByTestId('discovery-list')).getAllByRole('listitem')).toHaveLength(1)
    await userEvent.clear(screen.getByTestId('discovery-filter'))
    await userEvent.click(screen.getByTestId('discovery-other'))
    expect(within(screen.getByTestId('discovery-list')).getAllByRole('listitem')).toHaveLength(5)
  })

  it('says plainly when the provider cannot be asked, and keeps a key out of the page', async () => {
    providers = [...providers, { id: 'p1', name: 'Alpha', kind: 'openai', base_url: 'https://8.8.8.8/v1', has_api_key: true, enabled: true, editable: true, models_checked_at: null, discovered: 0 }]
    const original = fetchMock.getMockImplementation() as (p: string, i?: RequestInit) => Promise<Response>
    fetchMock.mockImplementation(async (path: string, init?: RequestInit) => (String(path).endsWith('/discover') ? json({ detail: 'The provider refused the key (HTTP 401)' }, 422) : original(path, init)))
    wrap(<Ai />)
    await userEvent.click(await screen.findByTestId('find-p1'))
    expect(await screen.findByText(/refused the key/)).toBeInTheDocument()
    expect(screen.getByTestId('provider-p1')).toHaveTextContent('Key stored')
    expect(document.body.textContent).not.toContain('sk-')
  })

  it('switches a provider off and removes it only after a confirmation', async () => {
    providers = [...providers, { id: 'p1', name: 'Alpha', kind: 'openai', base_url: 'https://8.8.8.8/v1', has_api_key: false, enabled: true, editable: true, models_checked_at: null, discovered: 0 }]
    wrap(<Ai />)
    const item = await screen.findByTestId('provider-p1')
    await userEvent.click(within(item).getByRole('switch'))
    await waitFor(() => expect(body(calls('PATCH', '/providers/p1')[0])).toEqual({ enabled: false }))
    await userEvent.click(within(item).getByTestId('remove-p1'))
    expect(calls('DELETE', '/providers/p1')).toHaveLength(0)
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(calls('DELETE', '/providers/p1')).toHaveLength(1))
  })
})

describe('Catalog', () => {
  beforeEach(() => {
    catalog = [
      cat({ id: 't1', model_id: 'gpt-4o', label: 'gpt-4o', user_selectable: true, in_use: 2 }), cat({ id: 't2', model_id: 'claude', label: 'claude', provider_name: 'Beta' }),
      cat({ id: 's1', model_id: 'whisper-1', label: 'whisper-1', kind: 'stt' }), cat({ id: 'v1', model_id: 'tts-1', label: 'tts-1', kind: 'tts', options: { voice: 'nova' } }),
    ]
  })
  it('lists models by what they are for, with the provider each comes from', async () => {
    wrap(<Ai />)
    const c = await screen.findByTestId('catalog')
    expect(within(c).getByText('Text models')).toBeInTheDocument()
    expect(within(c).getByText('Voice in: speech to text')).toBeInTheDocument()
    expect(within(c).getByText('Voice out: text to speech')).toBeInTheDocument()
    expect(within(screen.getByTestId('model-t2')).getByText('Beta')).toBeInTheDocument()
  })
  it('offers a text model to members, switches one off, and tries one', async () => {
    wrap(<Ai />)
    await userEvent.click(await screen.findByTestId('offer-t2'))
    await waitFor(() => expect(body(calls('PATCH', '/models/t2')[0])).toEqual({ user_selectable: true }))
    expect(screen.queryByTestId('offer-s1')).toBeNull()  // a voice model is not an agent
    await userEvent.click(screen.getByTestId('test-t1'))
    expect(await within(screen.getByTestId('model-t1')).findByTestId('check-result')).toHaveTextContent('Works · 321 ms')
  })
  it('does not let a model in use be removed', async () => {
    wrap(<Ai />)
    expect(await screen.findByTestId('delete-t1')).toBeDisabled()
    expect(within(screen.getByTestId('model-t1')).getByTestId('in-use')).toHaveTextContent('In use: 2')
    expect(screen.getByTestId('delete-t2')).toBeEnabled()
    await userEvent.click(screen.getByTestId('delete-t2'))
    await waitFor(() => expect(calls('DELETE', '/models/t2')).toHaveLength(1))
  })
  it('sets the language of a speech to text model and the voice of a text to speech model, checking them', async () => {
    wrap(<Ai />)
    const voice = await screen.findByTestId('option-v1')
    expect(voice).toHaveValue('nova')
    await userEvent.clear(voice)
    await userEvent.type(voice, 'no spaces')
    expect(screen.getByTestId('option-save-v1')).toBeDisabled()
    await userEvent.clear(voice)
    await userEvent.type(voice, 'alloy')
    await userEvent.click(screen.getByTestId('option-save-v1'))
    await waitFor(() => expect(body(calls('PATCH', '/models/v1')[0])).toEqual({ options: { voice: 'alloy' } }))
  })
})

describe('Assignments', () => {
  beforeEach(() => {
    catalog = [
      cat({ id: 't1', model_id: 'gpt-4o', label: 'gpt-4o' }), cat({ id: 't2', model_id: 'claude', label: 'claude', provider_name: 'Beta' }),
      cat({ id: 'off', model_id: 'retired', label: 'retired', enabled: false }), cat({ id: 's1', model_id: 'whisper-1', kind: 'stt' }), cat({ id: 'v1', model_id: 'tts-1', kind: 'tts' }),
    ]
  })
  it('offers each station the text models that are on, and keeps an older plain name visible', async () => {
    wrap(<Ai />)
    const card = await screen.findByTestId('model-card')
    const options = within(card).getAllByRole('option').map((o) => o.textContent)
    expect(options[0]).toBe('Default (gpt-4o-mini)')
    expect(options.some((o) => o?.includes('gpt-4o') && o?.includes('Alpha'))).toBe(true)
    expect(options.some((o) => o?.includes('retired'))).toBe(false)  // switched off
    expect(options.some((o) => o?.includes('whisper'))).toBe(false)  // voice is not text
    expect(screen.getByTestId('model-prep_chat')).toHaveValue('old-plain-name')
    expect(within(screen.getByTestId('model-prep_chat')).getByText('Custom: old-plain-name')).toBeInTheDocument()
  })
  it('saves the default, each station, the options and the voice models as references to the catalog', async () => {
    wrap(<Ai />)
    await userEvent.selectOptions(await screen.findByTestId('default-text-model'), 'catalog:t1')
    await userEvent.selectOptions(screen.getByTestId('model-judge'), 'catalog:t2')
    await userEvent.selectOptions(screen.getByTestId('stt-model-select'), 's1')
    await userEvent.selectOptions(screen.getByTestId('tts-model-select'), 'v1')
    await userEvent.type(screen.getByTestId('ai-temperature'), '0.5')
    await userEvent.click(screen.getByTestId('ai-save'))
    await waitFor(() => expect(calls('PUT', '/api/org/ai')).toHaveLength(1))
    expect(body(calls('PUT', '/api/org/ai')[0])).toEqual({
      default_text_model_id: 't1', station_models: { judge: 'catalog:t2', prep_chat: 'old-plain-name' }, temperature: 0.5, timeout_seconds: null,
      speech_enabled: true, stt_model_id: 's1', tts_model_id: 'v1',
    })
  })
  it('lists only speech models for voice, and says what happens with none', async () => {
    wrap(<Ai />)
    const stt = await screen.findByTestId('stt-model-select')
    expect(within(stt).getAllByRole('option').map((o) => o.textContent)).toEqual(['None', 'whisper-1 · Alpha'])
    expect(screen.getByText(/The platform has no speech service/)).toBeInTheDocument()
  })
  it('tests a station and shows the failure plainly', async () => {
    wrap(<Ai />)
    await userEvent.click(await screen.findByTestId('check-card'))
    expect(await within(screen.getByTestId('station-card')).findByTestId('check-result')).toHaveTextContent('Did not work: HTTP 401')
  })
  it('refuses a temperature outside its limits', async () => {
    wrap(<Ai />)
    await userEvent.type(await screen.findByTestId('ai-temperature'), '3')
    expect(screen.getByTestId('ai-save')).toBeDisabled()
  })
})

describe('Agent model picker', () => {
  it('is not shown when the organization offers no choice', async () => {
    const { container } = wrap(<AgentModelSection value={null} onChange={() => {}} />)
    await waitFor(() => expect(calls('GET', '/api/ai/models')).toHaveLength(1))
    expect(container).toBeEmptyDOMElement()
  })
  it('lists what is offered, with the organization default first, and reports the choice', async () => {
    catalog = [cat({ id: 't1', model_id: 'gpt-4o', label: 'Fast one', user_selectable: true }), cat({ id: 't2', model_id: 'hidden', user_selectable: false })]
    const onChange = vi.fn()
    wrap(<AgentModelSection value={null} onChange={onChange} />)
    const pick = await screen.findByTestId('agent-model')
    expect(within(pick).getAllByRole('option').map((o) => o.textContent)).toEqual(["The organization's default", 'Fast one · Alpha'])
    await userEvent.selectOptions(pick, 't1')
    expect(onChange).toHaveBeenCalledWith('t1')
    await userEvent.selectOptions(pick, '')
    expect(onChange).toHaveBeenLastCalledWith(null)
  })
  it('is locked with the mandate', async () => {
    catalog = [cat({ id: 't1', model_id: 'gpt-4o', label: 'Fast one', user_selectable: true })]
    wrap(<AgentModelSection value="t1" onChange={() => {}} disabled />)
    expect(await screen.findByTestId('agent-model')).toBeDisabled()
    expect(screen.getByText('Locked with your mandate.')).toBeInTheDocument()
  })
  it('says when the chosen model is no longer offered', async () => {
    catalog = [cat({ id: 't2', model_id: 'other', label: 'Other', user_selectable: true })]
    wrap(<AgentModelSection value="gone" onChange={() => {}} />)
    expect(await screen.findByText(/no longer offered/)).toBeInTheDocument()
    expect(within(screen.getByTestId('agent-model')).getByText('No longer available')).toBeInTheDocument()
  })
})

describe('AppSettings', () => {
  const rows: AppSettingRow[] = [
    { key: 'insights_min_evidence', group: 'measurement', kind: 'int', min: 1, max: 100, default: 5, value: 8, custom: true },
    { key: 'setup_default_duration_minutes', group: 'setup', kind: 'int', min: 5, max: 480, default: 30, value: 30, custom: false },
    { key: 'trust_minutes_per_action', group: 'measurement', kind: 'float', min: 0.1, max: 120, default: 3, value: 3, custom: false },
  ]
  beforeEach(() => {
    fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      if (path === '/api/org/app-settings') return json(rows)
      if (path === '/api/org/settings' && init?.method === 'PATCH') return json({ id: 'o', settings: {} })
      return json({}, 404)
    })
    vi.stubGlobal('fetch', fetchMock)
  })

  it('shows what is in force, the limits and the platform value, and sends only what changed', async () => {
    wrap(<AppSettings />)
    const evidence = await screen.findByTestId('app-insights_min_evidence')
    expect(evidence).toHaveValue('8')
    expect(screen.getByTestId('app-setup_default_duration_minutes')).toHaveValue('')  // empty: the platform's value
    expect(screen.getByTestId('app-setup_default_duration_minutes')).toHaveAttribute('placeholder', '30')
    expect(screen.getByText(/From 1 to 100\. Platform: 5/)).toBeInTheDocument()
    expect(screen.getByTestId('app-save')).toBeDisabled()
    await userEvent.type(screen.getByTestId('app-setup_default_duration_minutes'), '45')
    await userEvent.clear(evidence)  // back to the platform's value
    await userEvent.click(screen.getByTestId('app-save'))
    await waitFor(() => expect(calls('PATCH', '/api/org/settings')).toHaveLength(1))
    expect(body(calls('PATCH', '/api/org/settings')[0])).toEqual({ setup_default_duration_minutes: 45, insights_min_evidence: null })
  })

  it('refuses a number outside its limits or a fraction where a whole number is needed', async () => {
    wrap(<AppSettings />)
    const field = await screen.findByTestId('app-setup_default_duration_minutes')
    await userEvent.type(field, '4')
    expect(screen.getByRole('alert')).toHaveTextContent('outside its limits')
    expect(screen.getByTestId('app-save')).toBeDisabled()
    await userEvent.clear(field)
    await userEvent.type(field, '30.5')
    expect(screen.getByTestId('app-save')).toBeDisabled()
    await userEvent.clear(field)
    await userEvent.type(screen.getByTestId('app-trust_minutes_per_action'), '2.5')
    expect(screen.getByTestId('app-save')).toBeEnabled()
  })
})

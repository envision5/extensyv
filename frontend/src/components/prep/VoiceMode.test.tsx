import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { VoiceMode } from './VoiceMode'
import { PrepWizard } from './PrepWizard'
import type { PrepSession } from '../../types'
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const question = { id: 'notes', topic: '', text: 'Anything else to read?', type: 'notes' as const, options: [], field: 'notes_extra', purpose: '', required: false, decision_id: '' }
const session = (over: Partial<PrepSession> = {}): PrepSession => ({
  id: 's1', extensyv_id: 'm1', status: 'answering', mode: 'voice', modes_used: ['voice'], plan_source: 'standard', plan_note: '', questions: [question], answers: {},
  current: question, sources: [], transcript: [], draft: null, readback: null,
  mail: { enabled: false, connected: null, can_connect: [], count: 0 }, voice: { configured: true, notice_given: false }, ...over,
})
let fetchMock: ReturnType<typeof vi.fn>
let speech = { configured: true, provider: 'mock', max_bytes: 900000 }
let stops = 0
class FakeRecorder {
  static isTypeSupported = (m: string) => m === 'audio/webm'
  state = 'inactive'
  mimeType = 'audio/webm'
  stream: { getTracks: () => { stop: () => void }[] }
  ondataavailable: ((e: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  constructor(stream: FakeRecorder['stream']) { this.stream = stream }
  start() { this.state = 'recording' }
  stop() { this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['voice bytes']) }); this.onstop?.() }
}
beforeEach(() => {
  speech = { configured: true, provider: 'mock', max_bytes: 900000 }
  stops = 0
  fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === '/api/speech/status') return json(speech)
    if (path.endsWith('/voice/notice')) return json(session({ voice: { configured: true, notice_given: true } }))
    if (path.endsWith('/voice/ask')) return json({ text: question.text, audio: 'QUJD', mime: 'audio/mpeg', speech_error: null })
    if (path.endsWith('/prep/voice') && init?.method === 'POST') {
      return json({ transcript: 'No notes', reply: 'Thanks. What matters to you?', answered: 'notes', done: false, audio: null, mime: null,
        speech_error: 'no voice today', session: session({ voice: { configured: true, notice_given: true }, answers: { notes: null } }) })
    }
    return json({ detail: 'not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('MediaRecorder', FakeRecorder)
  vi.stubGlobal('Audio', class { src: string; constructor(s: string) { this.src = s } play() { return Promise.resolve() } pause() { stops++ } })
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } })
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); Reflect.deleteProperty(navigator, 'mediaDevices') })
function renderVoice(s: PrepSession, refresh = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><VoiceMode id="m1" session={s} refresh={refresh} /></QueryClientProvider>)
  return refresh
}
describe('voice mode', () => {
  it('says so when the server has no speech service', async () => {
    speech = { configured: false, provider: null as unknown as string, max_bytes: 0 }
    renderVoice(session())
    expect(await screen.findByText(/Voice is not set up on this server/)).toBeInTheDocument()
    expect(screen.queryByTestId('voice-talk')).not.toBeInTheDocument()
  })
  it('explains how voice works and waits for the person before the microphone is offered', async () => {
    const refresh = renderVoice(session())
    const notice = await screen.findByTestId('voice-notice')
    expect(notice).toHaveTextContent('does not keep the recording')
    expect(screen.queryByTestId('voice-talk')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('voice-understand'))
    await waitFor(() => expect(refresh).toHaveBeenCalled())
    expect(fetchMock.mock.calls.some(([p]) => String(p).endsWith('/voice/notice'))).toBe(true)
  })
  it('records while the button is held, sends one clip, shows what was heard and says when the voice failed', async () => {
    const now = vi.spyOn(Date, 'now')
    const refresh = renderVoice(session({ voice: { configured: true, notice_given: true } }))
    const talk = await screen.findByTestId('voice-talk')
    expect(screen.getByTestId('voice-question')).toHaveTextContent('Anything else to read?')
    now.mockReturnValue(1000)
    fireEvent.pointerDown(talk)
    await waitFor(() => expect(talk).toHaveAttribute('aria-pressed', 'true'))
    now.mockReturnValue(4000)
    fireEvent.pointerUp(talk)
    const heard = await screen.findByTestId('voice-heard')
    expect(heard).toHaveTextContent('No notes')
    expect(heard).toHaveTextContent('What matters to you?')
    const send = fetchMock.mock.calls.filter(([p, init]) => String(p).endsWith('/prep/voice') && init?.method === 'POST')
    expect(send).toHaveLength(1)
    const form = (send[0][1] as RequestInit).body as FormData
    expect(form.get('audio')).toBeInstanceOf(Blob)
    expect(await screen.findByText(/could not speak this time: no voice today/)).toBeInTheDocument()
    expect(refresh).toHaveBeenCalled()
  })
  it('does not send a tap that recorded nothing worth hearing', async () => {
    const now = vi.spyOn(Date, 'now')
    renderVoice(session({ voice: { configured: true, notice_given: true } }))
    const talk = await screen.findByTestId('voice-talk')
    now.mockReturnValue(1000)
    fireEvent.pointerDown(talk)
    await waitFor(() => expect(talk).toHaveAttribute('aria-pressed', 'true'))
    now.mockReturnValue(1100)
    fireEvent.pointerUp(talk)
    expect(await screen.findByText(/That was too short/)).toBeInTheDocument()
    expect(fetchMock.mock.calls.some(([p, init]) => String(p).endsWith('/prep/voice') && init?.method === 'POST')).toBe(false)
  })
  it('stops the assistant when the person starts to talk', async () => {
    renderVoice(session({ voice: { configured: true, notice_given: true } }))
    await userEvent.click(await screen.findByTestId('voice-hear'))
    await waitFor(() => expect(fetchMock.mock.calls.some(([p]) => String(p).endsWith('/voice/ask'))).toBe(true))
    fireEvent.pointerDown(screen.getByTestId('voice-talk'))
    await waitFor(() => expect(stops).toBeGreaterThan(0))
  })
})
describe('mail in the wizard', () => {
  function renderWizard(s: PrepSession) {
    fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      if (path === '/api/extensyvs/m1/prep' && (init?.method ?? 'GET') === 'GET') return json(s)
      if (path === '/api/extensyvs/m1/prep' && init?.method === 'PATCH') { const b = JSON.parse(String(init.body)); s = { ...s, mail: { ...s.mail, enabled: b.mail } }; return json(s) }
      if (path === '/api/me/integrations/google') return json({ authorize_url: 'https://accounts.example.test/auth' })
      return json({ detail: 'not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><PrepWizard extensyvId="m1" onConfirmed={() => {}} /></QueryClientProvider>)
  }
  beforeEach(() => vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }))
  it('offers to connect mail with its own read-only permission, and never reads it until switched on', async () => {
    renderWizard(session({ mode: 'form', mail: { enabled: false, connected: null, can_connect: ['google'], count: 0 } }))
    expect(await screen.findByTestId('prep-mail')).toHaveTextContent('read-only')
    expect(screen.queryByTestId('mail-switch')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('mail-connect-google'))
    await waitFor(() => expect(fetchMock.mock.calls.some(([p, init]) => p === '/api/me/integrations/google' && JSON.parse(String(init?.body)).mail === true)).toBe(true))
  })
  it('lets the person switch mail on and off for this Extensyv', async () => {
    renderWizard(session({ mode: 'form', mail: { enabled: false, connected: 'google', can_connect: ['google'], count: 0 } }))
    await userEvent.click(await screen.findByTestId('mail-switch'))
    await waitFor(() => expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'PATCH' && JSON.parse(String(init.body)).mail === true)).toBe(true))
  })
  it('shows nothing about mail when the server cannot ask for it', async () => {
    renderWizard(session({ mode: 'form' }))
    await screen.findByTestId('prep-wizard')
    expect(screen.queryByTestId('prep-mail')).not.toBeInTheDocument()
  })
})

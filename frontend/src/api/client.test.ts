import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, browser, safeReturnTo, setCsrfToken } from './client'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const ME = {
  user: { id: 'alice', name: 'Alice Chen', title: '', email: 'alice@acme.example', status: 'active' },
  org: { id: 'acme-org', name: 'Acme Corp', slug: 'acme' },
  membership: { role: 'owner', functional_roles: [] },
  orgs: [],
  csrf_token: 'csrf-123',
  session: { method: 'dev', expires_at: '', idle_minutes: 60 },
}

describe('api client', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  let go: ReturnType<typeof vi.spyOn>
  beforeEach(() => {
    fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    go = vi.spyOn(browser, 'go').mockImplementation(() => {})
    setCsrfToken(null)
    window.history.replaceState(null, '', '/extensyvs/m1?decision=d1')
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('turns an unreachable server into an ApiError with status 0 and a readable message', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    const err = await api.extensyvs().catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(0)
    expect(err.message).toMatch(/could not reach the server/i)
  })
  it('sends the CSRF token from /api/me on POST, with same-origin credentials', async () => {
    fetchMock.mockResolvedValueOnce(json(200, ME)).mockResolvedValueOnce(json(200, { id: 'm1' }))
    await api.me()
    await api.start('m1')
    const [path, init] = fetchMock.mock.calls[1]
    expect(path).toBe('/api/extensyvs/m1/start')
    expect(init.method).toBe('POST')
    expect(init.credentials).toBe('same-origin')
    expect(init.headers['X-CSRF-Token']).toBe('csrf-123')
    expect(init.headers['X-User-Id']).toBeUndefined()
  })

  it('does not send the CSRF token on GET', async () => {
    setCsrfToken('csrf-123')
    fetchMock.mockResolvedValueOnce(json(200, []))
    await api.extensyvs()
    expect(fetchMock.mock.calls[0][1].headers['X-CSRF-Token']).toBeUndefined()
  })

  it('sends someone whose session ended to the login page, returning here afterwards', async () => {
    fetchMock.mockResolvedValueOnce(json(401, { detail: 'Sign in required' }))
    await expect(api.extensyvs()).rejects.toMatchObject({ status: 401, message: 'Sign in required' })
    expect(go).toHaveBeenCalledWith(`/login?return_to=${encodeURIComponent('/extensyvs/m1?decision=d1')}`)
  })

  it('lets the auth gate handle a 401 from /api/me itself', async () => {
    fetchMock.mockResolvedValueOnce(json(401, { detail: 'Sign in required' }))
    await expect(api.me()).rejects.toBeInstanceOf(ApiError)
    expect(go).not.toHaveBeenCalled()
  })

  it('reports 403 details without redirecting', async () => {
    fetchMock.mockResolvedValueOnce(json(403, { detail: 'Organization admin role required' }))
    await expect(api.members()).rejects.toMatchObject({ status: 403, message: 'Organization admin role required' })
    expect(go).not.toHaveBeenCalled()
  })

  it('only accepts same-site return paths', () => {
    expect(safeReturnTo('/inbox?x=1')).toBe('/inbox?x=1')
    expect(safeReturnTo('//evil.example')).toBe('/')
    expect(safeReturnTo('https://evil.example')).toBe('/')
    expect(safeReturnTo(null)).toBe('/')
  })

  it('builds the SSO URL with the return path and login hint', () => {
    expect(api.ssoLoginUrl('/inbox', ' bob@acme.example ')).toBe('/auth/login?return_to=%2Finbox&login_hint=bob%40acme.example')
    expect(api.ssoLoginUrl('/', '')).toBe('/auth/login?return_to=%2F')
  })
})

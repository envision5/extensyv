import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { browser } from '../api/client'
import Login from './Login'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const DEV_USERS = [
  { email: 'alice@acme.example', name: 'Alice Chen', title: 'VP Operations', orgs: ['Acme Corp'] },
  { email: 'carol@acme.example', name: 'Carol Okafor', title: 'General Counsel', orgs: ['Acme Corp'] },
]

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Login />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Login', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => {
    fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      if (path === '/auth/config') return json({ sso: true, dev_login: true })
      if (path === '/auth/dev-users') return json(DEV_USERS)
      if (path === '/auth/dev-login' && init?.method === 'POST') return json({ ok: true })
      return json({ detail: 'not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('offers SSO and one-click development sign-in, and shows the error from the redirect', async () => {
    renderAt('/login?error=Sign-in%20could%20not%20be%20verified')
    expect(await screen.findByRole('button', { name: 'Sign in with SSO' })).toBeInTheDocument()
    expect(await screen.findByTestId('dev-login-alice@acme.example')).toHaveTextContent('Alice Chen')
    expect(screen.getByTestId('dev-login-carol@acme.example')).toHaveTextContent('General Counsel')
    expect(screen.getByRole('alert')).toHaveTextContent('Sign-in could not be verified')
  })

  it('signs in as a development user and goes back where the person was', async () => {
    const go = vi.spyOn(browser, 'go').mockImplementation(() => {})
    renderAt('/login?return_to=%2Finbox')
    await userEvent.click(await screen.findByTestId('dev-login-alice@acme.example'))
    await waitFor(() => expect(go).toHaveBeenCalledWith('/inbox'))
    const call = fetchMock.mock.calls.find(([p]) => p === '/auth/dev-login')!
    expect(JSON.parse(call[1].body)).toEqual({ email: 'alice@acme.example' })
  })

  it('starts SSO with the work email as login hint', async () => {
    const go = vi.spyOn(browser, 'go').mockImplementation(() => {})
    renderAt('/login?return_to=%2Fadmin')
    await userEvent.type(await screen.findByLabelText(/Work email/), 'bob@acme.example')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in with SSO' }))
    expect(go).toHaveBeenCalledWith('/auth/login?return_to=%2Fadmin&login_hint=bob%40acme.example')
  })

  it('hides development sign-in when the server does not allow it', async () => {
    fetchMock.mockImplementation(async (path: string) =>
      path === '/auth/config' ? json({ sso: true, dev_login: false }) : json({ detail: 'Not found' }, 404))
    renderAt('/login')
    expect(await screen.findByRole('button', { name: 'Sign in with SSO' })).toBeInTheDocument()
    expect(screen.queryByText('Development sign-in')).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalledWith('/auth/dev-users', expect.anything())
  })
})

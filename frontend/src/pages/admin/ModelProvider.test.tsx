import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ModelProvider from './ModelProvider'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const STORED = {
  configured: true, source: 'organization', provider: 'openai', base_url: 'https://llm.acme.example/v1',
  model: 'gpt-4o-mini', has_api_key: true, updated_by: 'alice', updated_at: '2025-01-01T00:00:00Z',
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ModelProvider /></QueryClientProvider>)
}

describe('Model provider', () => {
  let fetchMock: ReturnType<typeof vi.fn>
  beforeEach(() => {
    fetchMock = vi.fn(async (path: string, init?: RequestInit) => {
      if (path === '/api/org/llm' && (!init?.method || init.method === 'GET')) return json(STORED)
      if (path === '/api/org/llm' && init?.method === 'PUT') return json({ ...STORED, ...JSON.parse(String(init.body)), has_api_key: true })
      return json({ detail: 'not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })
  const putBody = () => {
    const call = fetchMock.mock.calls.find(([p, init]) => p === '/api/org/llm' && init?.method === 'PUT')!
    return JSON.parse(call[1].body)
  }

  it("shows the organization's provider and keeps the stored key when the key field is left blank", async () => {
    renderPage()
    expect(await screen.findByTestId('llm-in-use')).toHaveTextContent("Your organization's")
    expect(screen.getByTestId('llm-api-key')).toHaveAttribute('placeholder', '•••••• stored — leave blank to keep')
    expect(screen.getByText(/Use a provider your data-processing agreement covers/)).toBeInTheDocument()
    await userEvent.clear(screen.getByTestId('llm-model'))
    await userEvent.type(screen.getByTestId('llm-model'), 'gpt-4.1')
    await userEvent.click(screen.getByTestId('llm-save'))
    await waitFor(() => expect(screen.getByText('Saved.')).toBeInTheDocument())
    const body = putBody()
    expect(body).toEqual({ provider: 'openai', base_url: 'https://llm.acme.example/v1', model: 'gpt-4.1' })
    expect('api_key' in body).toBe(false)
  })

  it('sends an empty api_key when "Remove stored key" is checked', async () => {
    renderPage()
    await userEvent.click(await screen.findByTestId('llm-remove-key'))
    await userEvent.click(screen.getByTestId('llm-save'))
    await waitFor(() => expect(screen.getByText('Saved.')).toBeInTheDocument())
    expect(putBody().api_key).toBe('')
  })

  it('sends a new key when one is typed', async () => {
    renderPage()
    await userEvent.type(await screen.findByTestId('llm-api-key'), 'sk-new')
    await userEvent.click(screen.getByTestId('llm-save'))
    await waitFor(() => expect(screen.getByText('Saved.')).toBeInTheDocument())
    expect(putBody().api_key).toBe('sk-new')
  })

  it('shows the platform default and the server error for a rejected URL', async () => {
    fetchMock.mockImplementation(async (path: string, init?: RequestInit) => {
      if (init?.method === 'PUT') return json({ detail: 'base_url must use https' }, 422)
      return path === '/api/org/llm' ? json({ configured: false, provider: 'mock', source: 'platform' }) : json({}, 404)
    })
    renderPage()
    expect(await screen.findByTestId('llm-in-use')).toHaveTextContent('Platform default')
    expect(screen.queryByTestId('llm-reset')).not.toBeInTheDocument()
    expect(screen.queryByTestId('llm-remove-key')).not.toBeInTheDocument()
    await userEvent.type(screen.getByTestId('llm-base-url'), 'http://10.0.0.1')
    await userEvent.type(screen.getByTestId('llm-model'), 'llama3')
    await userEvent.click(screen.getByTestId('llm-save'))
    expect(await screen.findByRole('alert')).toHaveTextContent('base_url must use https')
  })
})

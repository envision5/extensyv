import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import ErrorBoundary from './ErrorBoundary'
import { EmptyState, ErrorState } from './ui'
import NotFound from '../pages/NotFound'

describe('EmptyState', () => {
  it('shows the ghost only when asked, and the given icon otherwise', () => {
    const { container, rerender } = render(<EmptyState ghost title="All quiet" />)
    expect(container.querySelector('[data-ghost]')).not.toBeNull()
    rerender(<EmptyState title="Plain" />)
    expect(container.querySelector('[data-ghost]')).toBeNull()
  })
})

describe('ErrorState', () => {
  it('keeps the real message and picks the hint by kind of failure', () => {
    const { rerender } = render(<ErrorState error={new ApiError(0, 'Extensyv could not reach the server.')} />)
    expect(screen.getByText('Extensyv could not reach the server.')).toBeInTheDocument()
    expect(screen.getByText(/The server is not answering/)).toBeInTheDocument()
    rerender(<ErrorState error={new ApiError(403, 'Owner only')} />)
    expect(screen.getByText('Owner only')).toBeInTheDocument()
    expect(screen.getByText(/not on the guest list/)).toBeInTheDocument()
    rerender(<ErrorState error={new ApiError(404, 'No such Extensyv')} />)
    expect(screen.getByText(/not where it used to be/)).toBeInTheDocument()
    rerender(<ErrorState error={new ApiError(500, 'Internal Server Error')} />)
    expect(screen.getByText(/plumbing gave up on the server side/)).toBeInTheDocument()
    rerender(<ErrorState error={new ApiError(400, 'Bad input')} />)
    expect(screen.getByText(/Nothing was lost/)).toBeInTheDocument()
  })
})

describe('NotFound', () => {
  it('names the missing address and offers the way home', () => {
    render(
      <MemoryRouter initialEntries={['/no/such/page']}>
        <Routes><Route path="*" element={<NotFound />} /></Routes>
      </MemoryRouter>,
    )
    expect(screen.getByTestId('not-found')).toHaveTextContent('There is no page at /no/such/page')
    expect(screen.getByRole('link', { name: 'Go to Home' })).toHaveAttribute('href', '/')
    expect(screen.getByRole('link', { name: 'Browse Extensyv spaces' })).toHaveAttribute('href', '/extensyvs')
  })
})

describe('ErrorBoundary', () => {
  afterEach(() => vi.restoreAllMocks())
  it('replaces a crashed screen with the crash screen, and keeps the technical message', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    function Boom(): never { throw new Error('kaboom') }
    render(<ErrorBoundary><Boom /></ErrorBoundary>)
    expect(screen.getByRole('alert')).toHaveTextContent('Something went bump')
    expect(screen.getByText('kaboom')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to Home' })).toHaveAttribute('href', '/')
  })
  it('renders its children when nothing throws', () => {
    render(<ErrorBoundary><p>fine</p></ErrorBoundary>)
    expect(screen.getByText('fine')).toBeInTheDocument()
  })
})

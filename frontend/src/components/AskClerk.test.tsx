import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api } from '../api/client'
import type { CardAsk, CardView } from '../types'
import AskClerk from './AskClerk'
import Card from './Card'

const card: CardView = {
  id: 'c1', decision_id: 'd1', extensyv_id: 'm1', extensyv_title: 'Q4', decision_title: 'Acme renewal', user_id: 'alice',
  card_type: 'disagreement', status: 'pending', iteration: 1, shown_at: '2026-01-01T10:00:00Z', viewed_at: null,
  response: null, response_option_id: null, response_at: null, user_note: null, decision_status: 'converging',
  blockers: { a: [] },
  payload: {
    decision_id: 'd1', title: 'Acme renewal', card_type: 'disagreement', summary: 'The agents split.',
    recommendation: '', recommended_option_id: null, confidence: 0.5,
    strongest_objection: 'The 18-month term locks the budget past the next review.', stakes: 'high', reversible: false,
    deadline: '2026-01-02T10:00:00Z',
    options: [{ id: 'approve', label: 'Go with Renew Acme' }, { id: 'object', label: 'Object' }],
    options_shown: [{ id: 'a', label: 'Renew Acme', amount: 240000, term_months: 18 }],
    factions: [{ option_id: 'a', label: 'Renew Acme', agents: ['Carol Okafor'], summary: '' }],
    escalations: [], convergence: { score: 0.6, reason: 'split', converged: false }, iteration: 1,
  } as CardView['payload'],
}

const empty: CardAsk = { card_id: 'c1', messages: [], turn_count: 0, max_turns: 40 }
const answered: CardAsk = {
  card_id: 'c1', turn_count: 1, max_turns: 40, engine: 'mock',
  messages: [
    { role: 'you', text: 'Why do the agents disagree?', at: '2026-01-01T10:00:00Z' },
    {
      role: 'clerk', text: 'Bob blocks the **18-month** term [discussion #47].', at: '2026-01-01T10:00:01Z',
      citations: ['discussion #47', 'card'],
      read: [{ tool: 'discussion', args: {}, summary: '17 turn(s)', error: false }], engine: 'mock',
    },
  ],
}

const wrap = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

afterEach(() => vi.restoreAllMocks())

describe('AskClerk', () => {
  it('offers the questions that fit this card and asks the one that is clicked', async () => {
    vi.spyOn(api, 'cardAsk').mockResolvedValue(empty)
    const ask = vi.spyOn(api, 'askClerk').mockResolvedValue(answered)
    wrap(<AskClerk card={card} open onClose={() => {}} />)

    await waitFor(() => expect(screen.getByTestId('clerk-suggestions')).toBeInTheDocument())
    const chips = screen.getAllByTestId('clerk-suggestion')
    expect(chips[0]).toHaveTextContent('Why do the agents disagree?')
    await userEvent.click(chips[0])

    await waitFor(() => expect(screen.getByTestId('clerk-turn')).toBeInTheDocument())
    expect(ask).toHaveBeenCalledWith('c1', 'Why do the agents disagree?')
    expect(screen.getByTestId('clerk-turn')).toHaveTextContent('18-month')  // bold marker is not shown raw
    expect(screen.getByTestId('clerk-citations')).toHaveTextContent('discussion #47')
    expect(screen.getByTestId('clerk-read')).toHaveTextContent('discussion (17 turn(s))')
    expect(screen.getByTestId('clerk-question')).toHaveTextContent('Why do the agents disagree?')
  })

  it('sends what was typed with Enter, and keeps it if the clerk cannot answer', async () => {
    vi.spyOn(api, 'cardAsk').mockResolvedValue(empty)
    vi.spyOn(api, 'askClerk').mockRejectedValue(new ApiError(409, 'The clerk could not read the record just now.'))
    wrap(<AskClerk card={card} open onClose={() => {}} />)
    const box = screen.getByTestId('clerk-input')
    await userEvent.type(box, 'What does the ledger record?{Enter}')
    await waitFor(() => expect(screen.getByText('The clerk could not read the record just now.')).toBeInTheDocument())
    expect(box).toHaveValue('What does the ledger record?')  // the question is not lost
  })

  it('clears the conversation without touching the card', async () => {
    vi.spyOn(api, 'cardAsk').mockResolvedValue(answered)
    const clear = vi.spyOn(api, 'clearAsk').mockResolvedValue(empty)
    wrap(<AskClerk card={card} open onClose={() => {}} />)
    await waitFor(() => expect(screen.getByTestId('clerk-turn')).toBeInTheDocument())
    await userEvent.click(screen.getByTestId('clerk-clear'))
    await waitFor(() => expect(clear).toHaveBeenCalledWith('c1'))
    await waitFor(() => expect(screen.queryByTestId('clerk-turn')).not.toBeInTheDocument())
  })
})

describe('Card with the clerk', () => {
  it('opens the panel from the actions when the inbox allows it, and not otherwise', async () => {
    vi.spyOn(api, 'cardAsk').mockResolvedValue(empty)
    const { rerender } = wrap(<Card card={card} onRespond={() => {}} ask />)
    expect(screen.queryByTestId('ask-clerk')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('card-ask'))
    await waitFor(() => expect(screen.getByTestId('ask-clerk')).toBeInTheDocument())
    expect(screen.getByTestId('card-ask')).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(screen.getByTestId('clerk-close'))
    expect(screen.queryByTestId('ask-clerk')).not.toBeInTheDocument()

    rerender(<QueryClientProvider client={new QueryClient()}><Card card={card} onRespond={() => {}} /></QueryClientProvider>)
    expect(screen.queryByTestId('card-ask')).not.toBeInTheDocument()
  })
})

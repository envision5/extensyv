import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { vi } from 'vitest'
import { api } from '../api/client'
import type { Decision } from '../types'
import { DecisionRecord } from './ExtensyvOutcome'

function decision(over: Partial<Decision> = {}): Decision {
  return {
    id: 'd1', extensyv_id: 'x1', title: 'Adopt a standing cap on vendor contract terms',
    description: '', decision_type: 'vote',
    options: [
      { id: 'cap12', label: 'Cap every term at 12 months' },
      { id: 'cap24', label: '24 months with a 90-day exit clause' },
    ],
    decider_id: 'alice', deadline: '', status: 'decided', phase: 'awaiting_human', iteration: 1,
    takeover_by: null, chosen_option_id: 'cap12', created_at: '', signoffs: ['legal'],
    tally: { rule: 'supermajority', eligible: 4, cast: 4, approve_by_option: { cap12: 3, cap24: 1 }, reject: 0,
             abstain: 0, quorum_required: 3, quorum_met: true, voting_open: false, opens_at: '', closes_at: '',
             status: 'passed', option_id: 'cap12', reason: '3 of 4 votes for Cap every term at 12 months',
             blockers: [] },
    ...over,
  } as Decision
}

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><DecisionRecord extensyvId="x1" /></QueryClientProvider>)
}

afterEach(() => vi.restoreAllMocks())

describe('what a closed decision space produced', () => {
  it('names the option that was chosen, the tally, and who signed it off', async () => {
    vi.spyOn(api, 'decisions').mockResolvedValue([decision()])
    show()
    await waitFor(() => expect(screen.getByTestId('record-outcome')).toBeInTheDocument())
    expect(screen.getByTestId('record-outcome')).toHaveTextContent('Cap every term at 12 months')
    expect(screen.getByText('3 of 4 votes for Cap every term at 12 months')).toBeInTheDocument()
    expect(screen.getByText(/legal/)).toBeInTheDocument()
    // Both documents are reachable: the minutes always, the resolution because it is decided.
    expect(screen.getByTestId('record-minutes')).toBeInTheDocument()
    expect(screen.getByTestId('record-resolution')).toBeInTheDocument()
  })

  it('does not offer a resolution for a decision that is still open', async () => {
    vi.spyOn(api, 'decisions').mockResolvedValue([
      decision({ status: 'converging', chosen_option_id: null, signoffs: [], tally: null }),
    ])
    show()
    await waitFor(() => expect(screen.getByTestId('record-outcome')).toBeInTheDocument())
    expect(screen.getByText('Not decided yet')).toBeInTheDocument()
    expect(screen.getByTestId('record-outcome')).toHaveTextContent(/still working/i)
    expect(screen.getByTestId('record-minutes')).toBeInTheDocument()
    expect(screen.queryByTestId('record-resolution')).not.toBeInTheDocument()
  })

  it('says so when the space has no decisions rather than rendering nothing', async () => {
    vi.spyOn(api, 'decisions').mockResolvedValue([])
    show()
    await waitFor(() => expect(screen.getByText(/no decisions/i)).toBeInTheDocument())
  })
})

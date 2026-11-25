import { render, screen } from '@testing-library/react'
import TallyBar from './TallyBar'
import type { Tally } from '../../types'

const base: Tally = {
  rule: 'majority', eligible: 4, cast: 3, approve_by_option: { acme: 2, beta: 1 }, reject: 0, abstain: 0, quorum_required: 3,
  quorum_met: true, voting_open: true, opens_at: '2026-01-01T00:00:00Z', closes_at: '2099-01-01T00:00:00Z', status: 'open', option_id: null,
  reason: null, blockers: [],
}

describe('TallyBar', () => {
  it('shows cast of eligible, the quorum, the status and every count', () => {
    render(<TallyBar tally={base} labels={{ acme: 'Renew Acme', beta: 'Switch to Beta' }} />)
    expect(screen.getByTestId('tally-cast')).toHaveTextContent('3 of 4 voted')
    expect(screen.getByTestId('tally-quorum')).toHaveTextContent('Quorum met (3)')
    expect(screen.getByTestId('tally-status')).toHaveTextContent('Voting')
    expect(screen.getByText('Renew Acme').parentElement).toHaveTextContent('Renew Acme2')
    expect(screen.getByText(/Not voted/)).toHaveTextContent('Not voted 1')
    // the bar itself is one image with the numbers in its name
    expect(screen.getByRole('img')).toHaveAccessibleName(/3 of 4 voted\. Renew Acme: 2, Switch to Beta: 1\. Against 0, abstain 0\./)
  })

  it('counts down while the notice period runs, and shows commit blockers once passed', () => {
    const { rerender } = render(<TallyBar tally={{ ...base, status: 'waiting_notice', cast: 0, approve_by_option: { acme: 0 }, opens_at: new Date(Date.now() + 3 * 3600_000).toISOString() }} labels={{}} />)
    expect(screen.getByTestId('tally-opens')).toHaveTextContent(/Voting opens in 3 hr/)
    expect(screen.getByTestId('tally-status')).toHaveTextContent('Notice period')
    rerender(<TallyBar tally={{ ...base, status: 'passed', option_id: 'acme', blockers: ['Requires legal sign-off'] }} labels={{ acme: 'Renew Acme' }} />)
    expect(screen.getByTestId('tally-status')).toHaveTextContent('Passed')
    expect(screen.getByText('Requires legal sign-off')).toBeInTheDocument()
  })

  it('says how many votes the quorum needs while it is not met', () => {
    render(<TallyBar tally={{ ...base, cast: 1, quorum_met: false }} labels={{}} compact />)
    expect(screen.getByTestId('tally-quorum')).toHaveTextContent('Quorum 3 votes')
    expect(screen.queryByText(/Not voted/)).not.toBeInTheDocument()
  })
})

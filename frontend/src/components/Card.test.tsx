import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Card from './Card'
import type { CardView } from '../types'

const base: CardView = {
  id: 'c1', decision_id: 'd1', extensyv_id: 'm1', extensyv_title: 'Q4', decision_title: 'Acme renewal', user_id: 'alice',
  card_type: 'recommendation', status: 'pending', iteration: 1, shown_at: '2026-01-01T10:00:00Z', viewed_at: null,
  response: null, response_option_id: null, response_at: null, user_note: null, decision_status: 'converging',
  blockers: { a: [] },
  payload: {
    decision_id: 'd1', title: 'Acme renewal', card_type: 'recommendation', summary: 'Approve Acme at $240k.',
    recommendation: 'Approve', recommended_option_id: 'a', confidence: 0.82,
    strongest_objection: 'Locks you in for 18 months; you said optionality matters.', stakes: 'medium', reversible: false,
    deadline: '2026-11-25T17:00:00Z',
    options: [
      { id: 'approve', label: 'Approve Acme', option_id: 'a' },
      { id: 'object', label: 'Object' }, { id: 'takeover', label: 'Take over' },
    ],
    options_shown: [{ id: 'a', label: 'Acme', amount: 240000 }], factions: [], escalations: [],
    convergence: { score: 0.9, reason: 'ok', converged: true }, iteration: 1,
  },
}

describe('Card', () => {
  it('always shows the strongest objection next to the recommendation', () => {
    render(<Card card={base} onRespond={() => {}} />)
    expect(screen.getByTestId('card-objection')).toHaveTextContent('Locks you in for 18 months')
    expect(screen.getByTestId('card-recommendation')).toHaveTextContent('Approve')
    expect(screen.getByText(/90%/)).toBeInTheDocument()  // the computed agreement between the agents' rankings
    expect(screen.queryByText(/82%/)).not.toBeInTheDocument()  // not the model's own confidence figure
    expect(screen.getByText('Hard to reverse')).toBeInTheDocument()
  })
  it('says what the agreement is, and for an old card that what it rested on was not recorded', () => {
    render(<Card card={base} onRespond={() => {}} />)
    expect(screen.getByText('Agent agreement')).toBeInTheDocument()
    expect(screen.getByTestId('card-basis')).toHaveTextContent('not recorded')
    expect(screen.getByTestId('card-basis')).toHaveTextContent('It is not the chance that the option is right.')
  })
  it('names whose agents ran without a written mandate, and stays quiet about it when all were written', () => {
    const people = (bob: 'written' | 'default' | 'empty') => [
      { user_id: 'alice', name: 'Alice', state: 'written' as const },
      { user_id: 'bob', name: 'Bob', state: bob },
      { user_id: 'carol', name: 'Carol', state: 'written' as const },
    ]
    const withBasis = (bob: 'written' | 'default' | 'empty'): CardView => ({
      ...base, payload: { ...base.payload, basis: { people: people(bob), written: bob === 'written' ? 3 : 2, total: 3, all_written: bob === 'written' } },
    })
    const { rerender } = render(<Card card={withBasis('written')} onRespond={() => {}} />)
    expect(screen.getByTestId('card-basis')).toHaveAttribute('data-all-written', 'true')
    expect(screen.getByTestId('card-basis')).toHaveTextContent('All 3 agents argued from a mandate their own person wrote.')
    rerender(<Card card={withBasis('default')} onRespond={() => {}} />)
    expect(screen.getByTestId('card-basis')).toHaveAttribute('data-all-written', 'false')
    expect(screen.getByTestId('card-basis')).toHaveTextContent('2 of 3 agents argued from a mandate their person wrote.')
    expect(screen.getByTestId('card-basis')).toHaveTextContent('No mandate was written for: Bob.')
    rerender(<Card card={withBasis('empty')} onRespond={() => {}} />)
    expect(screen.getByTestId('card-basis')).toHaveTextContent('The mandate was left empty for: Bob.')
  })

  it('offers exactly approve, object and take over', async () => {
    const onRespond = vi.fn()
    render(<Card card={base} onRespond={onRespond} />)
    await userEvent.click(screen.getByTestId('card-approve-a'))
    expect(onRespond).toHaveBeenCalledWith('approve', 'a')
    expect(screen.getByTestId('card-object')).toBeInTheDocument()
    expect(screen.getByTestId('card-takeover')).toBeInTheDocument()
  })

  it('requires a reason to object', async () => {
    const onRespond = vi.fn()
    render(<Card card={base} onRespond={onRespond} />)
    await userEvent.click(screen.getByTestId('card-object'))
    expect(screen.getByTestId('card-submit')).toBeDisabled()
    await userEvent.type(screen.getByTestId('card-note'), '12 months or walk.')
    await userEvent.click(screen.getByTestId('card-submit'))
    expect(onRespond).toHaveBeenCalledWith('object', undefined, '12 months or walk.')
  })

  it('disables approval and says why while a constraint blocks it', () => {
    render(<Card card={{ ...base, blockers: { a: ['Waiting for legal sign-off'] } }} onRespond={() => {}} />)
    expect(screen.getByTestId('card-approve-a')).toBeDisabled()
    expect(screen.getByTestId('card-blocker')).toHaveTextContent('legal sign-off')
  })

  it('shows the factions on a disagreement card, with one approve button per faction', () => {
    const card: CardView = {
      ...base, card_type: 'disagreement',
      payload: {
        ...base.payload, card_type: 'disagreement', recommendation: 'No consensus', recommended_option_id: null,
        factions: [
          { option_id: 'a', label: 'Acme', agents: ['Alice'], summary: 'Cheapest.' },
          { option_id: 'b', label: 'Beta', agents: ['Bob'], summary: 'Shorter term.' },
        ],
        options: [
          { id: 'approve', label: 'Go with Acme', option_id: 'a' }, { id: 'approve', label: 'Go with Beta', option_id: 'b' },
          { id: 'object', label: 'Object' }, { id: 'takeover', label: 'Take over' },
        ],
      },
      blockers: { a: [], b: [] },
    }
    render(<Card card={card} onRespond={() => {}} />)
    expect(screen.getByTestId('card-no-consensus')).toHaveTextContent('No consensus')
    expect(screen.queryByTestId('card-recommendation')).not.toBeInTheDocument() // a split card recommends nothing
    expect(screen.getByTestId('card-factions')).toHaveTextContent('Shorter term.')
    expect(screen.getByTestId('card-approve-a')).toBeEnabled()
    expect(screen.getByTestId('card-approve-b')).toBeEnabled()
  })

  it('is inert when read-only (the card as it sits in the ledger)', () => {
    render(<Card card={{ ...base, status: 'answered', response: 'approve' }} readOnly />)
    expect(screen.queryByTestId('card-approve-a')).not.toBeInTheDocument()
    expect(screen.getByTestId('card-objection')).toBeInTheDocument()
  })
  describe('more than two options', () => {
    const labels = { a: 'Acme', b: 'Beta', c: 'Core', d: 'Delta' }
    const many: CardView = {
      ...base,
      payload: {
        ...base.payload, recommended_option_id: 'c',
        options: [
          ...Object.entries(labels).map(([option_id, label]) => ({ id: 'approve' as const, label: `Approve ${label}`, option_id })),
          { id: 'object', label: 'Object' }, { id: 'takeover', label: 'Take over' },
        ],
      },
      blockers: { a: [], b: [], c: [], d: ['Waiting for legal'] },
    }
    it('leads with the recommended option and keeps every other option in a drop-down', async () => {
      const onRespond = vi.fn()
      render(<Card card={many} onRespond={onRespond} />)
      expect(screen.getByTestId('card-approve-c')).toBeInTheDocument() // the room's answer leads, alone
      expect(screen.queryByTestId('card-approve-a')).not.toBeInTheDocument()
      const menu = screen.getByTestId('card-options-menu')
      expect(menu).toHaveTextContent('See all 4 options')
      await userEvent.click(menu)
      // the decider can overrule the room without leaving the card
      expect(await screen.findByTestId('card-option-a')).toHaveTextContent('Acme')
      expect(screen.getByTestId('card-option-b')).toHaveTextContent('Beta')
      expect(screen.getByTestId('card-option-d')).toHaveAttribute('aria-disabled', 'true') // blocked: readable, not choosable
      expect(screen.getByTestId('card-option-d')).toHaveTextContent('Waiting for legal')
      await userEvent.click(screen.getByTestId('card-option-b'))
      expect(onRespond).toHaveBeenCalledWith('approve', 'b')
    })
    it('has no drop-down when the recommendation is the only option', () => {
      render(<Card card={{ ...base, payload: { ...many.payload, options: many.payload.options.filter((o) => o.id !== 'approve' || o.option_id === 'c') } }} onRespond={() => {}} />)
      expect(screen.queryByTestId('card-options-menu')).not.toBeInTheDocument()
      expect(screen.getByTestId('card-approve-c')).toBeInTheDocument()
    })
  })
})
import { constraintLabel, decisionState, groupByRound, money } from './format'
import type { Message } from '../types'

const msg = (id: string, iteration: number, round: number, kind: Message['kind'], actor_kind: Message['actor_kind'] = 'agent'): Message => ({
  id, seq: Number(id), extensyv_id: 'm', decision_id: 'd', actor_id: 'a', actor_kind, actor_name: 'A', iteration, round, kind,
  content: id, metadata: {}, created_at: '2026-01-01T00:00:00Z',
})

describe('groupByRound', () => {
  it('starts a new group when the round or the iteration changes', () => {
    const groups = groupByRound([
      msg('1', 1, 1, 'proposal'), msg('2', 1, 1, 'proposal'), msg('3', 1, 2, 'evidence'),
      msg('4', 2, 1, 'proposal'),
    ])
    expect(groups.map((g) => [g.iteration, g.round, g.messages.length])).toEqual([[1, 1, 2], [1, 2, 1], [2, 1, 1]])
  })

  it('folds round-0 system notes into the round that follows', () => {
    const groups = groupByRound([msg('1', 1, 0, 'system', 'system'), msg('2', 1, 1, 'proposal')])
    expect(groups).toHaveLength(1)
    expect(groups[0].round).toBe(1)
  })
})

describe('format helpers', () => {
  it('formats money compactly', () => {
    expect(money(240000)).toBe('$240k')
    expect(money(292800)).toBe('$292.8k')
    expect(money(1_500_000)).toBe('$1.5M')
    expect(money(null)).toBe('—')
  })

  it('labels decision state from status and phase', () => {
    expect(decisionState('decided', 'idle').label).toBe('Decided')
    expect(decisionState('open', 'takeover').label).toBe('Human has the floor')
    expect(decisionState('escalated', 'awaiting_human').label).toBe('Split: needs you')
  })

  it('falls back to a readable constraint label', () => {
    expect(constraintLabel({ kind: 'max_term_months', label: '', params: { max: 24 } })).toBe('No term longer than 24 months')
  })
})
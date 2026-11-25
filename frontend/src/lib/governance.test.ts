import i18n from '../i18n'
import { approvalsNeeded, quorumNeeded, ruleSummary, tallySegments } from './governance'
import type { Tally } from '../types'

const t = i18n.t.bind(i18n)
const three = ['Alice', 'Bob', 'Carol']

describe('approvalsNeeded / quorumNeeded (mirror services/governance.py)', () => {
  it('needs more than half for a majority and the threshold share for a supermajority', () => {
    expect(approvalsNeeded('majority', 3)).toBe(2)
    expect(approvalsNeeded('majority', 4)).toBe(3)
    expect(approvalsNeeded('supermajority', 3)).toBe(2) // 2/3 of 3 = 2
    expect(approvalsNeeded('supermajority', 3, 0.75)).toBe(3)
    expect(approvalsNeeded('unanimous', 5)).toBe(5)
  })
  it('reads a quorum at or below 1 as a share and above 1 as a head count', () => {
    expect(quorumNeeded(0.5, 5)).toBe(3)
    expect(quorumNeeded(2, 5)).toBe(2)
    expect(quorumNeeded(null, 5)).toBe(0)
  })
})

describe('ruleSummary', () => {
  it('says how a majority passes, with the numbers', () => {
    expect(ruleSummary({ rule: 'majority', voters: three }, t))
      .toBe('Passes when 2 of 3 voters approve the same option (more than half of the votes cast; abstentions do not count).')
  })
  it('names the decider for a single-decider decision and ignores voting extras', () => {
    expect(ruleSummary({ rule: 'single', voters: three, vetoes: ['Bob'], decider: 'Alice' }, t)).toBe('Alice decides after the agents deliberate.')
  })
  it('gives the supermajority share and head count', () => {
    expect(ruleSummary({ rule: 'supermajority', threshold: 0.75, voters: ['A', 'B', 'C', 'D'] }, t))
      .toBe('Passes when at least 75% of the votes cast approve the same option: 3 of 4 if everyone votes.')
  })
  it('lists required approvers, veto holders, quorum and notice', () => {
    const s = ruleSummary({ rule: 'approvers', voters: three, approvers: ['Alice', 'Carol'], vetoes: ['Bob'], quorum: 2, notice_hours: 24 }, t)
    expect(s).toBe('Passes when every required approver (Alice and Carol) approves the same option. Bob can veto it. At least 2 votes must be cast. Voting opens 24 hours after the decision is created.')
  })
  it('explains consent and unanimity', () => {
    expect(ruleSummary({ rule: 'consent', voters: three }, t)).toMatch(/^Passes unless someone objects/)
    expect(ruleSummary({ rule: 'unanimous', voters: three }, t)).toBe('Passes only when all 3 voters approve the same option. One vote against fails it.')
  })
  it('is translated', async () => {
    await i18n.changeLanguage('es')
    expect(ruleSummary({ rule: 'majority', voters: three }, i18n.t.bind(i18n))).toMatch(/^Se aprueba cuando 2 de 3 votantes/)
    await i18n.changeLanguage('en')
  })
})

describe('tallySegments', () => {
  it('orders options by approvals and counts who has not voted', () => {
    const tally = { eligible: 5, cast: 3, approve_by_option: { a: 1, b: 2 }, reject: 0, abstain: 0 } as unknown as Tally
    const s = tallySegments(tally, { a: 'Acme', b: 'Beta' })
    expect(s.options.map((o) => o.label)).toEqual(['Beta', 'Acme'])
    expect(s.remaining).toBe(2)
  })
})

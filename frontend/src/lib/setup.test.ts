import { describe, expect, it } from 'vitest'
import { acceptSuggestions, configFromDraft, decisionsFromDraft, defaultRule, ruleError, toggleWeekday, withFreq } from './setup'
import { blankConfig } from '../components/formats/FormatSetup'
import type { RecurrenceRule, SetupDraft, SuggestedConstraint } from '../types'

const draft = (over: Partial<SetupDraft> = {}): SetupDraft => ({
  title: 'Renewal', objective: '', agenda: [], format: 'decision', format_config: {}, duration_minutes: 30, start_time: null,
  decisions: [], invitees: [{ user_id: 'bob', authority_level: 'consulted' }], unmatched: [], suggested_constraints: [],
  live_recommended: false, live_reason: '', notes: [], source: { drafted_by: 'offline' }, ...over,
})
const sug = (kind: SuggestedConstraint['kind'], params: Record<string, unknown>): SuggestedConstraint =>
  ({ kind, params, label: kind, quote: 'q', reason: 'r', suggested: true })

describe('suggested limits', () => {
  const all = [sug('max_amount', { max: 100000 }), sug('required_signoff', { role: 'legal' }), sug('rule', { text: 'Never auto-renew' })]
  it('only the ticked ones become constraints, and without the quote', () => {
    const out = acceptSuggestions(all, new Set([0, 2]), [])
    expect(out.map((c) => c.kind)).toEqual(['max_amount', 'rule'])
    expect(Object.keys(out[0]).sort()).toEqual(['kind', 'label', 'params'])
    expect(acceptSuggestions(all, new Set(), [])).toEqual([])
  })
  it('never adds the same limit twice', () => {
    const once = acceptSuggestions(all, new Set([0]), [])
    expect(acceptSuggestions(all, new Set([0, 1]), once).map((c) => c.kind)).toEqual(['max_amount', 'required_signoff'])
  })
})

describe('a draft in the form', () => {
  it('fills decisions with their options, amounts and terms, and always leaves two option rows', () => {
    const d = draft({ decisions: [{ title: 'Renew?', description: '', decision_type: 'other', options: [{ label: 'Renew', amount: 120000, term_months: 24 }] }] })
    const [x] = decisionsFromDraft(d, 'alice')
    expect(x.title).toBe('Renew?')
    expect(x.decider).toBe('alice')
    expect(x.options).toHaveLength(2)
    expect(x.options[0]).toMatchObject({ label: 'Renew', amount: '120000', term: '24' })
  })
  it('gives one blank decision when the draft has none', () => {
    expect(decisionsFromDraft(draft(), 'alice')).toHaveLength(1)
  })
  it('keeps the format inputs it carries and ignores a kind it does not know', () => {
    const c = configFromDraft(draft({ format: 'conversation_prep', format_config: { kind: 'feedback', topic: 'Q3' } }), blankConfig())
    expect(c).toMatchObject({ kind: 'feedback', topic: 'Q3' })
    expect(configFromDraft(draft({ format_config: { kind: 'bogus' } }), blankConfig()).kind).toBe('1:1')
  })
})

describe('the repeat rule', () => {
  it('suggests every week on the start weekday and time', () => {
    const monday = new Date(2030, 0, 7, 9, 5)
    expect(defaultRule(monday, 'Europe/Madrid')).toEqual({ freq: 'weekly', interval: 1, weekdays: [0], time: '09:05', tz: 'Europe/Madrid' })
    expect(defaultRule(new Date(2030, 0, 13, 18, 0), 'UTC').weekdays).toEqual([6]) // Sunday is 6
  })
  it('toggles weekdays in order', () => {
    let r: RecurrenceRule = defaultRule(new Date(2030, 0, 7, 9, 0), 'UTC')
    r = toggleWeekday(toggleWeekday(r, 4), 2)
    expect(r.weekdays).toEqual([0, 2, 4])
    expect(toggleWeekday(r, 0).weekdays).toEqual([2, 4])
  })
  it('flags what the server would refuse', () => {
    const ok = defaultRule(new Date(2030, 0, 7, 9, 0), 'UTC')
    expect(ruleError(ok, 24)).toBeNull()
    expect(ruleError({ ...ok, weekdays: [] }, 24)).toBe('weekdays')
    expect(ruleError({ ...ok, time: '9am' }, 24)).toBe('time')
    expect(ruleError({ ...ok, interval: 0 }, 24)).toBe('interval')
    expect(ruleError({ ...ok, freq: 'monthly' }, 24)).toBe('day')
    expect(ruleError(ok, 0)).toBe('lead')
    expect(ruleError(ok, 24 * 15)).toBe('lead')
  })
  it('keeps what still applies when the frequency changes', () => {
    const start = new Date(2030, 0, 15, 9, 0)
    const weekly = defaultRule(start, 'UTC')
    const monthly = withFreq(weekly, 'monthly', start)
    expect(monthly).toEqual({ freq: 'monthly', interval: 1, time: '09:00', tz: 'UTC', day_of_month: 15 })
    expect(ruleError(monthly, 24)).toBeNull()
    expect(withFreq(monthly, 'daily', start)).toEqual({ freq: 'daily', interval: 1, time: '09:00', tz: 'UTC' })
  })
})

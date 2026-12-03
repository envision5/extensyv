import { describe, expect, it } from 'vitest'
import { answered, groupFields, move, requiredLeft, showValue, stepOf } from './prep'
import type { PrepDraftField, PrepQuestion, PrepSession } from '../types'
const q = (id: string, required = true): PrepQuestion => ({ id, topic: '', text: id, type: 'text', options: [], field: 'notes', purpose: '', required, decision_id: '' })
const session = (over: Partial<PrepSession>): PrepSession => ({
  extensyv_id: 'm', status: 'answering', mode: 'form', modes_used: ['form'], plan_source: 'standard', plan_note: '', questions: [q('a'), q('b'), q('c', false)],
  answers: {}, current: null, sources: [], transcript: [], draft: null, readback: null,
  mail: { enabled: false, connected: null, can_connect: [], count: 0 }, voice: { configured: false, notice_given: false }, ...over,
})
const field = (over: Partial<PrepDraftField>): PrepDraftField => ({ id: 'f', field: 'rule', value: 'x', origin: 'stated', source: '', question_id: '', accepted: true, ...over })
describe('prep helpers', () => {
  it('says which step a person is on', () => {
    expect(stepOf(undefined)).toBe('start')
    expect(stepOf(session({ status: 'none' }))).toBe('start')
    expect(stepOf(session({}))).toBe('questions')
    expect(stepOf(session({ draft: { fields: [] } }))).toBe('draft')
    expect(stepOf(session({ draft: { fields: [] }, readback: { summary: '', scenarios: [], all_ok: false } }))).toBe('readback')
    expect(stepOf(session({ status: 'confirmed' }))).toBe('confirmed')
  })
  it('counts what is still required and what is answered, skipped questions included', () => {
    const s = session({ answers: { a: 'x', c: null } })
    expect(requiredLeft(s).map((x) => x.id)).toEqual(['b'])
    expect(answered(s)).toBe(2)
  })
  it('writes values the way people read them', () => {
    expect(showValue(field({ field: 'priorities', value: ['cost', 'speed'] }))).toBe('cost › speed')
    expect(showValue(field({ field: 'term_limit', value: 12 }))).toBe('12 months')
    expect(showValue(field({ field: 'stakes_above', value: 250000 }))).toBe((250000).toLocaleString())
  })
  it('groups fields in the order of a mandate and leaves empty groups out', () => {
    const g = groupFields([field({ id: '1', field: 'rule' }), field({ id: '2', field: 'priorities', value: ['a'] }), field({ id: '3', field: 'rule' })])
    expect(g.map((x) => [x.field, x.items.length])).toEqual([['priorities', 1], ['rule', 2]])
  })
  it('moves an item within an ordering and ignores moves outside it', () => {
    expect(move(['a', 'b', 'c'], 0, 2)).toEqual(['b', 'c', 'a'])
    expect(move(['a', 'b', 'c'], 2, 1)).toEqual(['a', 'c', 'b'])
    expect(move(['a', 'b'], 0, 5)).toEqual(['a', 'b'])
  })
})

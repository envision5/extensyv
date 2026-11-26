import { describe, expect, it } from 'vitest'
import { comparisonState, duration, evidence, percent } from './measure'
import type { ShadowComparison } from '../types'

const cmp = (over: Partial<ShadowComparison> = {}): ShadowComparison => ({
  decision_id: 'd1', title: 'Renew?', recorded: true, real_option_id: 'a', recorded_before_card: true,
  card_kind: 'recommendation', recommended_option_id: 'a', matched: true, ...over,
})

describe('percent', () => {
  it('rounds to a whole percent and reports nothing as nothing', () => {
    expect(percent(0.666)).toBe(67)
    expect(percent(0)).toBe(0)
    expect(percent(null)).toBeNull()
    expect(percent(undefined)).toBeNull()
  })
})

describe('evidence', () => {
  it('says how many more closed decisions a type needs', () => {
    expect(evidence({ closed: 2, needed: 5, measured: false })).toEqual({ have: 2, needed: 5, missing: 3 })
    expect(evidence({ closed: 7, needed: 5, measured: true }).missing).toBe(0)
  })
})

describe('comparisonState', () => {
  it('tells apart every case the server can send', () => {
    expect(comparisonState(cmp({ recorded: false, matched: null }))).toBe('unrecorded')
    expect(comparisonState(cmp({ card_kind: null, matched: null }))).toBe('waiting')
    expect(comparisonState(cmp({ card_kind: 'disagreement', matched: null }))).toBe('no_advice')
    expect(comparisonState(cmp())).toBe('matched')
    expect(comparisonState(cmp({ matched: false, real_option_id: 'b' }))).toBe('differed')
  })
})

describe('duration', () => {
  it('picks the unit a person would say', () => {
    expect(duration(45)).toEqual({ value: 45, unit: 'min' })
    expect(duration(150)).toEqual({ value: 2.5, unit: 'h' })
    expect(duration(60 * 24 * 3)).toEqual({ value: 3, unit: 'd' })
  })
})

import { describe, expect, it } from 'vitest'
import { furthestOpen, stepsFor } from './wizard'

describe('stepsFor', () => {
  it('gives decision formats constraints and decisions, and the other formats their inputs', () => {
    expect(stepsFor(true)).toEqual(['format', 'basics', 'constraints', 'people', 'decisions', 'options', 'review'])
    expect(stepsFor(false)).toEqual(['format', 'basics', 'inputs', 'people', 'options', 'review'])
  })
  it('always starts with the format and ends with the review', () => {
    for (const d of [true, false]) {
      const s = stepsFor(d)
      expect(s[0]).toBe('format')
      expect(s[s.length - 1]).toBe('review')
    }
  })
})

describe('furthestOpen', () => {
  const steps = stepsFor(true)
  it('stops at the first step with missing required fields', () => {
    expect(furthestOpen(steps, { basics: false, decisions: false })).toBe(1)
    expect(furthestOpen(steps, { basics: true, decisions: false })).toBe(4)
  })
  it('opens every step, the review included, when nothing is missing', () => {
    expect(furthestOpen(steps, { basics: true, decisions: true, options: true })).toBe(steps.length - 1)
    expect(furthestOpen(steps, {})).toBe(steps.length - 1)
  })
  it('does not let a later problem hide an earlier one', () => {
    expect(furthestOpen(steps, { options: false, basics: false })).toBe(1)
  })
})

import { describe, expect, it } from 'vitest'
import { niceTop } from './niceTop'
describe('niceTop', () => {
  it('rounds up to 1, 2, 5 or 10 times a power of ten', () => {
    expect([0.3, 1, 1.5, 3.5, 6.5, 12, 70, 130].map(niceTop)).toEqual([0.5, 1, 2, 5, 10, 20, 100, 200])
  })
  it('gives an empty chart an axis', () => {
    expect([0, -1, NaN].map(niceTop)).toEqual([1, 1, 1])
  })
})
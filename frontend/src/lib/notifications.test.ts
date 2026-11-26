import { describe, expect, it } from 'vitest'
import { addRung, ladderFor, ladderProblem, looksLikeInternationalNumber, minutesLabel, MAX_RUNGS, removeRung, setWait, toggleChannel, urlBase64ToUint8Array, withLadder } from './notifications'
import type { LadderRung } from '../types'
const base: LadderRung[] = [{ channels: ['in_app'], wait: 10 }, { channels: ['email'], wait: 60 }]
describe('ladder editing', () => {
  it('adds and removes a channel, and drops a rung that is left empty', () => {
    expect(toggleChannel(base, 0, 'push', true)[0].channels).toEqual(['in_app', 'push'])
    expect(toggleChannel(base, 1, 'email', false)).toEqual([base[0]])
    expect(toggleChannel(base, 0, 'in_app', true)[0].channels).toEqual(['in_app'])
  })
  it('keeps waits to whole minutes within a day', () => {
    expect(setWait(base, 0, 7.6)[0].wait).toBe(8)
    expect(setWait(base, 0, -5)[0].wait).toBe(0)
    expect(setWait(base, 0, 99999)[0].wait).toBe(1440)
    expect(setWait(base, 0, Number.NaN)[0].wait).toBe(0)
  })
  it('stops adding rungs at the limit', () => {
    let l: LadderRung[] = []
    for (let i = 0; i < MAX_RUNGS + 3; i++) l = addRung(l, 'sms')
    expect(l).toHaveLength(MAX_RUNGS)
    expect(removeRung(base, 0)).toEqual([base[1]])
  })
  it('says what is wrong with a ladder that cannot be saved', () => {
    expect(ladderProblem(base)).toBeNull()
    expect(ladderProblem([{ channels: [], wait: 1 }])).toBe('empty_rung')
  })
  it('shows the persons own ladder, or the shipped default, and can go back to the default', () => {
    const defaults = { low: [], normal: base, high: [] }
    expect(ladderFor(undefined, 'normal', defaults)).toEqual({ ladder: base, custom: false })
    const own = withLadder({}, 'normal', [{ channels: ['sms'], wait: 5 }])
    expect(ladderFor(own, 'normal', defaults)).toEqual({ ladder: [{ channels: ['sms'], wait: 5 }], custom: true })
    expect(withLadder(own, 'normal', null)).toEqual({})
    expect(withLadder({ '*': { normal: base, high: base } }, 'high', null)).toEqual({ '*': { normal: base } })
  })
})
describe('small helpers', () => {
  it('decodes a VAPID key', () => {
    expect(Array.from(urlBase64ToUint8Array('AQID'))).toEqual([1, 2, 3])
    expect(Array.from(urlBase64ToUint8Array('-_8'))).toEqual([251, 255])
  })
  it('checks phone numbers loosely and the server checks them for real', () => {
    expect(looksLikeInternationalNumber('+34 600 111 222')).toBe(true)
    expect(looksLikeInternationalNumber('600111222')).toBe(false)
  })
  it('writes minutes the way people read them', () => {
    expect([5, 60, 90, 120].map(minutesLabel)).toEqual(['5 min', '1 h', '1 h 30 min', '2 h'])
  })
})

import { describe, expect, it } from 'vitest'
import { MAX_CLIP_BYTES, clipProblem, clipUrl, pickRecorderMime } from './voice'
describe('voice helpers', () => {
  it('picks the first format the browser can record', () => {
    expect(pickRecorderMime((m) => m === 'audio/webm')).toBe('audio/webm')
    expect(pickRecorderMime((m) => m.startsWith('audio/webm'))).toBe('audio/webm;codecs=opus')
    expect(pickRecorderMime(() => false)).toBeUndefined()
  })
  it('does not send a tap, an empty clip or one the server would refuse', () => {
    expect(clipProblem(0, 3)).toBe('empty')
    expect(clipProblem(MAX_CLIP_BYTES + 1, 30)).toBe('too_big')
    expect(clipProblem(5000, 0.2)).toBe('too_short')
    expect(clipProblem(5000, 2)).toBeNull()
  })
  it('builds a data URL', () => {
    expect(clipUrl('AAAA', 'audio/mpeg')).toBe('data:audio/mpeg;base64,AAAA')
  })
})

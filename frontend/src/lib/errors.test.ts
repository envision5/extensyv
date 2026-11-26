import { describe, expect, it } from 'vitest'
import { errorKind } from './errors'

describe('errorKind', () => {
  it.each([
    [{ status: 0 }, 'network'],
    [new TypeError('Failed to fetch'), 'network'],
    [{ status: 403 }, 'forbidden'],
    [{ status: 404 }, 'missing'],
    [{ status: 410 }, 'missing'],
    [{ status: 500 }, 'server'],
    [{ status: 503 }, 'server'],
    [{ status: 400 }, 'other'],
    [{ status: 409 }, 'other'],
    [new Error('boom'), 'other'],
    ['text', 'other'],
    [null, 'other'],
    [undefined, 'other'],
  ])('classifies %j as %s', (error, kind) => {
    expect(errorKind(error)).toBe(kind)
  })
})

import { beforeEach, describe, expect, it } from 'vitest'
import { getInboxHeading, setInboxHeading } from './theme'

describe('inbox heading preference', () => {
  beforeEach(() => localStorage.clear())

  it('is shown until the person hides it, and remembers the choice', () => {
    expect(getInboxHeading()).toBe(true)
    setInboxHeading(false)
    expect(getInboxHeading()).toBe(false)
    setInboxHeading(true)
    expect(getInboxHeading()).toBe(true)
    expect(localStorage.getItem('extensyv-inbox-heading')).toBeNull()
  })
})

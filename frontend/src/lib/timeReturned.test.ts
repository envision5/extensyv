import { describe, expect, it } from 'vitest'
import { monthKey, timeReturned } from './timeReturned'

const trend = [{ month: '2026-10', hours_returned: 1.5 }, { month: '2026-11', hours_returned: 3.5 }]

describe('timeReturned', () => {
  it('reads the current and previous month from the trend', () => {
    expect(timeReturned(trend, 5, new Date('2026-11-25T12:00:00Z'))).toEqual({
      thisMonth: 3.5, lastMonth: 1.5, series: [1.5, 3.5],
      months: [{ month: '2026-10', hours: 1.5 }, { month: '2026-11', hours: 3.5 }],
    })
  })

  it('uses the UTC month, as the backend does', () => {
    // 21:00 on 30 Nov in New York is already 1 Dec in UTC
    expect(monthKey(new Date('2026-12-01T01:00:00Z'))).toBe('2026-12')
    expect(timeReturned(trend, 5, new Date('2026-12-01T01:00:00Z'))?.thisMonth).toBe(0)
    expect(timeReturned(trend, 5, new Date('2026-12-01T01:00:00Z'))?.lastMonth).toBe(3.5)
  })

  it('crosses a year boundary', () => {
    const t = [{ month: '2026-12', hours_returned: 2 }]
    expect(timeReturned(t, 2, new Date('2027-01-05T00:00:00Z'))).toMatchObject({ thisMonth: 0, lastMonth: 2 })
  })

  it('falls back to the running total when there is no monthly breakdown', () => {
    expect(timeReturned(undefined, 4.25, new Date('2026-11-25T00:00:00Z'))).toEqual({ thisMonth: 4.25, lastMonth: null, series: [], months: [] })
  })

  it('lists real calendar months, with 0 where a month has no row, and at most six', () => {
    const t = [{ month: '2026-03', hours_returned: 9 }, { month: '2026-08', hours_returned: 2 }, { month: '2026-10', hours_returned: 4 }]
    const m = timeReturned(t, 15, new Date('2026-11-10T00:00:00Z'))?.months
    expect(m?.map((x) => x.month)).toEqual(['2026-06', '2026-07', '2026-08', '2026-09', '2026-10', '2026-11'])
    expect(m?.map((x) => x.hours)).toEqual([0, 0, 2, 0, 4, 0])
  })
  it('starts the months at the first month with data, so a new account is not drawn with empty history', () => {
    const t = [{ month: '2026-10', hours_returned: 1 }]
    expect(timeReturned(t, 1, new Date('2026-11-10T00:00:00Z'))?.months.map((x) => x.month)).toEqual(['2026-10', '2026-11'])
  })
  it('crosses a year boundary in the months list', () => {
    const t = [{ month: '2026-11', hours_returned: 1 }]
    expect(timeReturned(t, 1, new Date('2027-01-05T00:00:00Z'))?.months.map((x) => x.month)).toEqual(['2026-11', '2026-12', '2027-01'])
  })
  it('is null when nothing is known, so the sidebar hides instead of showing 0', () => {
    expect(timeReturned(undefined, undefined)).toBeNull()
  })
})

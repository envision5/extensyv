/** One definition of "hours returned this month", used by the sidebar and the Insights page so they cannot disagree.
 *
 * The backend buckets decisions by UTC calendar month ("2026-11"), so the current month is read in UTC too. A local
 * month key would put the last hours of a month in the wrong bucket for anyone behind or ahead of UTC. */
export interface MonthPoint {
  month: string
  hours_returned?: number | null
}

export interface TimeReturned {
  thisMonth: number
  lastMonth: number | null
  series: number[]
}

export const monthKey = (d: Date): string => `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`

export function timeReturned(trend: MonthPoint[] | undefined, total: number | null | undefined, now: Date = new Date()): TimeReturned | null {
  const points = trend ?? []
  if (total == null && !points.length) return null
  const at = (key: string) => points.find((p) => p.month === key)?.hours_returned ?? 0
  const previous = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 1, 1))
  return {
    // with no monthly breakdown at all, the running total is the best figure there is
    thisMonth: points.length ? at(monthKey(now)) : total ?? 0,
    lastMonth: points.length ? at(monthKey(previous)) : null,
    series: points.slice(-6).map((p) => p.hours_returned ?? 0),
  }
}

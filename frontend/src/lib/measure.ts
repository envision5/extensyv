/** Pure helpers for Insights by meeting type and for shadow comparisons, so every screen reads them the same way. */
import type { ShadowComparison, TypeInsight } from '../types'

/** A share as a whole percent, or null when there is nothing to report. */
export function percent(rate: number | null | undefined): number | null {
  return rate == null || Number.isNaN(rate) ? null : Math.round(rate * 100)
}

/** How far a meeting type is from having enough evidence to show rates. */
export function evidence(row: Pick<TypeInsight, 'closed' | 'needed' | 'measured'>): { have: number; needed: number; missing: number } {
  return { have: row.closed, needed: row.needed, missing: row.measured ? 0 : Math.max(0, row.needed - row.closed) }
}

export type ComparisonState =
  | 'unrecorded'  // the owner has not said what the real meeting decided
  | 'waiting'     // recorded, but no card to compare with yet
  | 'no_advice'   // a split card recommends nothing, so there is nothing to match
  | 'matched'
  | 'differed'

export function comparisonState(c: ShadowComparison): ComparisonState {
  if (!c.recorded) return 'unrecorded'
  if (c.card_kind === null) return 'waiting'
  if (c.matched === null) return 'no_advice'
  return c.matched ? 'matched' : 'differed'
}

/** Minutes as the shortest readable duration: 45 min, 2.5 h, 1.5 d. */
export function duration(minutes: number): { value: number; unit: 'min' | 'h' | 'd' } {
  if (minutes < 90) return { value: Math.round(minutes), unit: 'min' }
  if (minutes < 60 * 36) return { value: Math.round(minutes / 6) / 10, unit: 'h' }
  return { value: Math.round(minutes / 144) / 10, unit: 'd' }
}

import type { Tone } from './format'
import type { PrepDraftField, PrepQuestion, PrepSession } from '../types'
/** Where a person is in the preparation, from what the server holds. One place, so every screen agrees. */
export type PrepStep = 'start' | 'questions' | 'draft' | 'readback' | 'confirmed'
export function stepOf(s: PrepSession | undefined): PrepStep {
  if (!s || s.status === 'none') return 'start'
  if (s.status === 'confirmed') return 'confirmed'
  if (s.readback) return 'readback'
  if (s.draft) return 'draft'
  return 'questions'
}
/** Required questions still open. The draft can be made when this is zero. */
export const requiredLeft = (s: PrepSession): PrepQuestion[] => s.questions.filter((q) => q.required && !(q.id in s.answers))
export const answered = (s: PrepSession): number => s.questions.filter((q) => q.id in s.answers).length
export const originTone: Record<PrepDraftField['origin'], Tone> = { stated: 'success', inferred: 'info', suggested: 'warning' }
/** How a draft field's value reads on screen. */
export function showValue(f: PrepDraftField): string {
  if (Array.isArray(f.value)) return f.value.join(' › ')
  if (f.field === 'term_limit') return `${f.value} months`
  if (f.field === 'stakes_above' && typeof f.value === 'number') return f.value.toLocaleString()
  return String(f.value)
}
/** Fields in the order people think about a mandate. */
export const FIELD_ORDER: PrepDraftField['field'][] = ['priorities', 'stakes_above', 'term_limit', 'red_line', 'rule', 'notes']
export function groupFields(fields: PrepDraftField[]): { field: PrepDraftField['field']; items: PrepDraftField[] }[] {
  return FIELD_ORDER.map((field) => ({ field, items: fields.filter((f) => f.field === field) })).filter((g) => g.items.length > 0)
}
/** Move one item in an ordering, for the rank question. */
export function move<T>(items: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return items
  const out = [...items]
  const [x] = out.splice(from, 1)
  out.splice(to, 0, x)
  return out
}

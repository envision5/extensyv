import type { LadderRung, NotificationChannelKind } from '../types'
/** Pure helpers behind the notification settings, so the screen and its tests agree on the rules. */
export const MAX_RUNGS = 8
export const MAX_WAIT = 24 * 60
export type Urgency = 'low' | 'normal' | 'high'
/** A ladder after one channel is switched on or off in a rung. A rung left with no channel is removed. */
export function toggleChannel(ladder: LadderRung[], index: number, channel: NotificationChannelKind, on: boolean): LadderRung[] {
  return ladder
    .map((r, i) => {
      if (i !== index) return r
      const set = new Set(r.channels)
      if (on) set.add(channel)
      else set.delete(channel)
      return { ...r, channels: [...set] }
    })
    .filter((r) => r.channels.length > 0)
}
export const setWait = (ladder: LadderRung[], index: number, wait: number): LadderRung[] =>
  ladder.map((r, i) => (i === index ? { ...r, wait: Math.min(MAX_WAIT, Math.max(0, Math.round(Number.isFinite(wait) ? wait : 0))) } : r))
export const addRung = (ladder: LadderRung[], channel: NotificationChannelKind): LadderRung[] =>
  ladder.length >= MAX_RUNGS ? ladder : [...ladder, { channels: [channel], wait: 30 }]
export const removeRung = (ladder: LadderRung[], index: number): LadderRung[] => ladder.filter((_, i) => i !== index)
/** Whether a ladder can be saved as it stands. */
export function ladderProblem(ladder: LadderRung[]): 'too_many' | 'empty_rung' | null {
  if (ladder.length > MAX_RUNGS) return 'too_many'
  return ladder.some((r) => r.channels.length === 0) ? 'empty_rung' : null
}
/** The ladder to show for an urgency: the person's own for every kind ("*"), or the shipped default. */
export function ladderFor(perKind: Record<string, Partial<Record<Urgency, LadderRung[]>>> | undefined, urgency: Urgency,
  defaults: Record<Urgency, LadderRung[]>): { ladder: LadderRung[]; custom: boolean } {
  const own = perKind?.['*']?.[urgency]
  return own ? { ladder: own, custom: true } : { ladder: defaults[urgency], custom: false }
}
/** `per_kind` with one urgency's ladder replaced, or put back to the default when `ladder` is null. */
export function withLadder(perKind: Record<string, Partial<Record<Urgency, LadderRung[]>>> | undefined, urgency: Urgency,
  ladder: LadderRung[] | null): Record<string, Partial<Record<Urgency, LadderRung[]>>> {
  const all = { ...(perKind ?? {}) }
  const star = { ...(all['*'] ?? {}) }
  if (ladder === null) delete star[urgency]
  else star[urgency] = ladder
  if (Object.keys(star).length) all['*'] = star
  else delete all['*']
  return all
}
export function urlBase64ToUint8Array(base64: string): Uint8Array {
  const pad = '='.repeat((4 - (base64.length % 4)) % 4)
  const raw = atob((base64 + pad).replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(raw, (c) => c.charCodeAt(0))
}
/** "+34600111222" shown as typed by a person, with a minimal check before the server's own. */
export const looksLikeInternationalNumber = (v: string) => /^\+[1-9]\d{6,14}$/.test(v.replace(/[\s\-().]/g, ''))
/** Minutes as the person reads them: 90 -> "1 h 30 min". */
export function minutesLabel(m: number): string {
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const r = m % 60
  return r ? `${h} h ${r} min` : `${h} h`
}

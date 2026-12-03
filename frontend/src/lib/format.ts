import type { Constraint, DecisionStatus, DecisionPhase, ExtensyvStatus, Message, OrgRole } from '../types'
import i18n, { locale } from '../i18n'

/* ---------------------------------------------------------------- numbers & dates (locale-aware, Intl) */

export const num = (v?: number | null, opts?: Intl.NumberFormatOptions): string =>
  v == null || Number.isNaN(v) ? '—' : new Intl.NumberFormat(locale(), opts).format(v)

/** Compact money as the card and tables show it: $240k, $292.8k, $1.5M. */
export const money = (v?: number | null): string => {
  if (v == null) return '—'
  // minimumFractionDigits: 0 because a currency style otherwise pads to the currency's minor units, which turned
  // 240000 into "240,00 mil US$" in Spanish: cents on a figure that is already rounded to thousands.
  if (locale() !== 'en') return new Intl.NumberFormat(locale(), { style: 'currency', currency: 'USD', notation: 'compact', minimumFractionDigits: 0, maximumFractionDigits: 1 }).format(v)
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(2).replace(/\.?0+$/, '')}M`
  if (v >= 1_000) return `$${(v / 1_000).toFixed(1).replace(/\.0$/, '')}k`
  return `$${v.toLocaleString(locale())}`
}

export const pct = (v: number): string => new Intl.NumberFormat(locale(), { style: 'percent', maximumFractionDigits: 0 }).format(v)
/** Full currency, e.g. $240,000.00 / 240.000,00 US$. */
export const currency = (v?: number | null, digits = 0): string =>
  v == null ? '—' : new Intl.NumberFormat(locale(), { style: 'currency', currency: 'USD', maximumFractionDigits: digits }).format(v)

export function when(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleString(locale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** The full, unambiguous date for tooltips and <time title>. */
export function fullDate(iso?: string | null): string {
  if (!iso) return ''
  return new Date(iso).toLocaleString(locale(), { dateStyle: 'full', timeStyle: 'short' })
}

export function day(iso?: string | null): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleDateString(locale(), { month: 'short', day: 'numeric' })
}

export function clock(iso?: string | null): string {
  if (!iso) return ''
  return new Date(iso).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

const rtf = () => new Intl.RelativeTimeFormat(locale(), { numeric: 'auto', style: 'short' })
const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 31_536_000], ['month', 2_592_000], ['week', 604_800], ['day', 86_400], ['hour', 3600], ['minute', 60],
]
/** "in 25 min", "3 days ago", "now". */
export function relTime(iso?: string | null, now: number = Date.now()): string {
  if (!iso) return '—'
  const s = (new Date(iso).getTime() - now) / 1000
  const abs = Math.abs(s)
  if (abs < 45) return rtf().format(0, 'second') // "now" / "ahora"
  for (const [unit, size] of UNITS) {
    if (abs >= size || unit === 'minute') return rtf().format(Math.round(s / size), unit)
  }
  return rtf().format(0, 'second')
}

export function monthLabel(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  return new Date(y, (m || 1) - 1, 1).toLocaleDateString(locale(), { month: 'short', year: 'numeric' })
}

/** "Nov" / "nov": the month alone, for tight axes where `monthLabel` is too wide. */
export function monthShort(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  return new Date(y, (m || 1) - 1, 1).toLocaleDateString(locale(), { month: 'short' })
}
export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`

export const initials = (name: string) =>
  name.split(/\s+/).filter(Boolean).map((s) => s[0]).slice(0, 2).join('').toUpperCase() || '?'

/* ---------------------------------------------------------------- semantic tones (see docs/brand-spec.md) */

/** Status tones. "accent" is reserved for the objection; everything else is a desaturated status color. */
export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'accent'

export const extensyvTone: Record<ExtensyvStatus, Tone> = {
  setup: 'neutral', locked: 'neutral', running: 'info', closed: 'success',
}
export const EXTENSYV_STATUS_LABEL: Record<ExtensyvStatus, string> = {
  get setup() { return i18n.t('status.extensyv.setup') }, get locked() { return i18n.t('status.extensyv.locked') },
  get running() { return i18n.t('status.extensyv.running') }, get closed() { return i18n.t('status.extensyv.closed') },
}
export function decisionState(status: DecisionStatus, phase: DecisionPhase): { label: string; tone: Tone } {
  const l = (k: string) => i18n.t(`status.decision.${k}`)
  if (status === 'decided') return { label: l('decided'), tone: 'success' }
  if (status === 'failed') return { label: l('failed'), tone: 'danger' }
  if (phase === 'takeover') return { label: l('takeover'), tone: 'warning' }
  if (phase === 'awaiting_human') return { label: status === 'escalated' ? l('split') : l('cardReady'), tone: 'warning' }
  if (phase === 'running') return { label: l('deliberating'), tone: 'info' }
  return { label: l('idle'), tone: 'neutral' }
}
export const ROUND_NAMES: Record<number, string> = {
  get 0() { return i18n.t('room.round.0') }, get 1() { return i18n.t('room.round.1') }, get 2() { return i18n.t('room.round.2') },
  get 3() { return i18n.t('room.round.3') }, get 4() { return i18n.t('room.round.4') },
}

export interface MessageGroup {
  key: string
  iteration: number
  round: number
  messages: Message[]
}

/** Consecutive messages of the same iteration and round share a header. Rounds appear in the order they happened. */
export function groupByRound(messages: Message[]): MessageGroup[] {
  const groups: MessageGroup[] = []
  for (const m of messages) {
    const round = m.kind === 'system' && m.round === 0 ? -1 : m.round
    const last = groups[groups.length - 1]
    if (last && last.iteration === m.iteration && (round === -1 || last.round === round || last.round === -1)) {
      if (round !== -1 && last.round === -1) last.round = round
      last.messages.push(m)
    } else {
      groups.push({ key: `${m.iteration}-${m.id}`, iteration: m.iteration, round, messages: [m] })
    }
  }
  return groups
}

/** How each message kind is labelled in the Room. */
export const KIND_TONE: Record<string, Tone> = {
  proposal: 'neutral', evidence: 'info', objection: 'accent', revision: 'success', directive: 'warning',
  convergence: 'neutral', system: 'neutral', position: 'neutral',
}

export function constraintLabel(c: Constraint): string {
  if (c.label) return c.label
  const p = c.params as Record<string, number | string>
  const l = (k: string, o: Record<string, unknown> = {}) => i18n.t(`setup.constraint.label.${k}`, o)
  switch (c.kind) {
    case 'max_amount': return l('max_amount', { amount: money(Number(p.max)) })
    case 'max_term_months': return l('max_term_months', { count: Number(p.max) })
    case 'approval_above': return l('approval_above', { amount: money(Number(p.amount)), who: p.approver_id ?? i18n.t('setup.constraint.theOwner') })
    case 'required_signoff': return l('required_signoff', { role: p.role })
    case 'field_max': return l('field_max', { field: p.field, max: num(Number(p.max)) })
    case 'field_min': return l('field_min', { field: p.field, min: num(Number(p.min)) })
    case 'field_required': return p.value != null && p.value !== '' ? l('field_required_value', { field: p.field, value: String(p.value) }) : l('field_required', { field: p.field })
    case 'rule': return String(p.text ?? '')
  }
}

export const ROLE_TONE: Record<OrgRole, Tone> = { owner: 'info', admin: 'info', member: 'neutral', auditor: 'warning', guest: 'neutral' }

export const formatLabel = (f?: string | null) => i18n.t(`formats.name.${f || 'decision'}`, { defaultValue: f ? f[0].toUpperCase() + f.slice(1).replace(/_/g, ' ') : 'Decision' })
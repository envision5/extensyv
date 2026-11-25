import type { Constraint, DecisionStatus, DecisionPhase, MeenoeStatus, Message, OrgRole } from '../types'

/* ---------------------------------------------------------------- numbers & dates (locale-aware, Intl) */

const nf = new Intl.NumberFormat(undefined)
export const num = (v?: number | null, opts?: Intl.NumberFormatOptions): string =>
  v == null || Number.isNaN(v) ? '—' : (opts ? new Intl.NumberFormat(undefined, opts) : nf).format(v)

/** Compact money as the card and tables show it: $240k, $292.8k, $1.5M. */
export const money = (v?: number | null): string => {
  if (v == null) return '—'
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(2).replace(/\.?0+$/, '')}M`
  if (v >= 1_000) return `$${(v / 1_000).toFixed(1).replace(/\.0$/, '')}k`
  return `$${v.toLocaleString()}`
}

export const pct = (v: number): string => `${Math.round(v * 100)}%`

export function when(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** The full, unambiguous date for tooltips and <time title>. */
export function fullDate(iso?: string | null): string {
  if (!iso) return ''
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'full', timeStyle: 'short' })
}

export function day(iso?: string | null): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function clock(iso?: string | null): string {
  if (!iso) return ''
  return new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto', style: 'short' })
const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 31_536_000], ['month', 2_592_000], ['week', 604_800], ['day', 86_400], ['hour', 3600], ['minute', 60],
]
/** "in 25 min", "3 days ago", "now". */
export function relTime(iso?: string | null, now: number = Date.now()): string {
  if (!iso) return '—'
  const s = (new Date(iso).getTime() - now) / 1000
  const abs = Math.abs(s)
  if (abs < 45) return 'now'
  for (const [unit, size] of UNITS) {
    if (abs >= size || unit === 'minute') return rtf.format(Math.round(s / size), unit)
  }
  return 'now'
}

export function monthLabel(ym: string): string {
  const [y, m] = ym.split('-').map(Number)
  return new Date(y, (m || 1) - 1, 1).toLocaleDateString(undefined, { month: 'short', year: 'numeric' })
}

export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`

export const initials = (name: string) =>
  name.split(/\s+/).filter(Boolean).map((s) => s[0]).slice(0, 2).join('').toUpperCase() || '?'

/* ---------------------------------------------------------------- semantic tones (see docs/brand-spec.md) */

/** Status tones. "accent" is reserved for the objection; everything else is a desaturated status color. */
export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'accent'

export const meenoeTone: Record<MeenoeStatus, Tone> = {
  setup: 'neutral', locked: 'neutral', running: 'info', closed: 'success',
}
export const MEENOE_STATUS_LABEL: Record<MeenoeStatus, string> = {
  setup: 'Setup', locked: 'Locked', running: 'Running', closed: 'Closed',
}

export function decisionState(status: DecisionStatus, phase: DecisionPhase): { label: string; tone: Tone } {
  if (status === 'decided') return { label: 'Decided', tone: 'success' }
  if (status === 'failed') return { label: 'Failed', tone: 'danger' }
  if (phase === 'takeover') return { label: 'Human has the floor', tone: 'warning' }
  if (phase === 'awaiting_human') return { label: status === 'escalated' ? 'Split: needs you' : 'Card ready', tone: 'warning' }
  if (phase === 'running') return { label: 'Deliberating', tone: 'info' }
  return { label: 'Not running', tone: 'neutral' }
}

export const ROUND_NAMES: Record<number, string> = {
  0: 'Setup', 1: 'Round 1 · Proposals', 2: 'Round 2 · Evidence', 3: 'Round 3 · Objections', 4: 'Round 4 · Revision',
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
  switch (c.kind) {
    case 'max_amount': return `No amount above ${money(Number(p.max))}`
    case 'max_term_months': return `No term longer than ${p.max} months`
    case 'approval_above': return `No commitment above ${money(Number(p.amount))} without ${p.approver_id ?? 'the owner'}`
    case 'required_signoff': return `Requires ${p.role} sign-off`
  }
}
export const ROLE_TONE: Record<OrgRole, Tone> = { owner: 'info', admin: 'info', member: 'neutral', auditor: 'warning', guest: 'neutral' }

export const FORMAT_LABEL: Record<string, string> = {
  decision: 'Decision', governance: 'Governance', incident: 'Incident', brainstorm: 'Brainstorm', status: 'Status',
}
export const formatLabel = (f?: string | null) => FORMAT_LABEL[f || 'decision'] ?? (f ? f[0].toUpperCase() + f.slice(1) : 'Decision')

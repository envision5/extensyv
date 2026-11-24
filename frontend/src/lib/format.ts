import type { Constraint, DecisionStatus, DecisionPhase, MeenoeStatus, Message, OrgRole } from '../types'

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

export function clock(iso?: string | null): string {
  if (!iso) return ''
  return new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export type Tone = 'slate' | 'indigo' | 'green' | 'amber' | 'red' | 'sky' | 'violet'

export const meenoeTone: Record<MeenoeStatus, Tone> = {
  setup: 'slate', locked: 'sky', running: 'indigo', closed: 'green',
}

export function decisionState(status: DecisionStatus, phase: DecisionPhase): { label: string; tone: Tone } {
  if (status === 'decided') return { label: 'Decided', tone: 'green' }
  if (status === 'failed') return { label: 'Failed', tone: 'red' }
  if (phase === 'takeover') return { label: 'Human has the floor', tone: 'violet' }
  if (phase === 'awaiting_human') return { label: status === 'escalated' ? 'Split: needs you' : 'Card ready', tone: 'amber' }
  if (phase === 'running') return { label: 'Deliberating', tone: 'indigo' }
  return { label: 'Not running', tone: 'slate' }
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

export const KIND_STYLE: Record<string, string> = {
  proposal: 'bg-indigo-50 text-indigo-700 ring-indigo-200',
  evidence: 'bg-sky-50 text-sky-700 ring-sky-200',
  objection: 'bg-red-50 text-red-700 ring-red-200',
  revision: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  directive: 'bg-violet-50 text-violet-700 ring-violet-200',
  convergence: 'bg-slate-100 text-slate-600 ring-slate-200',
  system: 'bg-slate-100 text-slate-500 ring-slate-200',
  position: 'bg-slate-100 text-slate-500 ring-slate-200',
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
export const ROLE_TONE: Record<OrgRole, Tone> = { owner: 'violet', admin: 'indigo', member: 'slate', auditor: 'amber' }

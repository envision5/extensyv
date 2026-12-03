/** Pure helpers for the setup assistant, so the Setup page and its tests agree. Nothing here talks to the server. */
import type { Authority, Constraint, RecurrenceRule, SetupDraft, SuggestedConstraint } from '../types'
import { blankDecision, blankOption, type DecisionDraft } from '../components/governance/DecisionForm'
import type { FormatConfigDraft } from '../components/formats/FormatSetup'

export const WEEKDAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const

/** A suggestion is only a suggestion until the owner ticks it. This is the constraint the Setup form then holds. */
export function constraintFromSuggestion(c: SuggestedConstraint): Constraint {
  return { kind: c.kind, label: c.label, params: { ...c.params } }
}

/** Constraints from the ticked suggestions, never from the unticked ones, and never twice. */
export function acceptSuggestions(all: SuggestedConstraint[], ticked: ReadonlySet<number>, existing: Constraint[]): Constraint[] {
  const have = new Set(existing.map((c) => JSON.stringify([c.kind, c.params])))
  const out: Constraint[] = []
  all.forEach((s, i) => {
    if (!ticked.has(i)) return
    const c = constraintFromSuggestion(s)
    const key = JSON.stringify([c.kind, c.params])
    if (!have.has(key)) { have.add(key); out.push(c) }
  })
  return [...existing, ...out]
}

export function decisionsFromDraft(d: SetupDraft, me: string): DecisionDraft[] {
  if (!d.decisions.length) return [blankDecision(me)]
  return d.decisions.map((x) => {
    const base = blankDecision(me)
    const options = x.options.map((o) => ({
      ...blankOption(), label: o.label, detail: o.detail ?? '',
      amount: o.amount !== undefined ? String(o.amount) : '', term: o.term_months !== undefined ? String(o.term_months) : '',
    }))
    while (options.length < 2) options.push(blankOption())
    return { ...base, title: x.title, description: x.description, type: x.decision_type, decider: x.decider_id ?? me, options }
  })
}

export function invitesFromDraft(d: SetupDraft): Record<string, Authority> {
  return Object.fromEntries(d.invitees.map((i) => [i.user_id, i.authority_level]))
}

/** The format inputs the draft carries (a brainstorm's problem, a conversation's kind), on top of the blank form. */
export function configFromDraft(d: SetupDraft, blank: FormatConfigDraft): FormatConfigDraft {
  const c = d.format_config ?? {}
  const text = (k: string) => (typeof c[k] === 'string' ? (c[k] as string) : '')
  const kinds = ['1:1', 'feedback', 'conflict', 'other'] as const
  // a learning draft carries its lessons as `modules`, or the owner's words as one lesson in `material`
  const mods = Array.isArray(c.modules)
    ? (c.modules as { title?: unknown; body?: unknown }[]).filter((m) => m && typeof m.title === 'string').map((m) => ({ title: String(m.title), body: typeof m.body === 'string' ? m.body : '' }))
    : text('material') ? [{ title: d.title || 'Material', body: text('material') }] : []
  return {
    ...blank, problem: text('problem'), period: text('period'), briefing: text('briefing'), topic: text('topic'),
    kind: kinds.find((k) => k === c.kind) ?? blank.kind, modules: mods.length ? mods : blank.modules,
  }
}

/** The rule an Extensyv starting at `start` suggests: every week on its weekday at its time, in the browser's zone. */
export function defaultRule(start: Date, tz: string): RecurrenceRule {
  const p = (n: number) => String(n).padStart(2, '0')
  return { freq: 'weekly', interval: 1, weekdays: [(start.getDay() + 6) % 7], time: `${p(start.getHours())}:${p(start.getMinutes())}`, tz }
}

export function toggleWeekday(rule: RecurrenceRule, day: number): RecurrenceRule {
  const days = new Set(rule.weekdays ?? [])
  if (days.has(day)) days.delete(day); else days.add(day)
  return { ...rule, weekdays: [...days].sort((a, b) => a - b) }
}

/** An i18n key under `setup.repeat.error`, or null when the rule is one the server accepts. */
export function ruleError(rule: RecurrenceRule, leadHours: number): string | null {
  if (!Number.isInteger(rule.interval) || rule.interval < 1 || rule.interval > 52) return 'interval'
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(rule.time)) return 'time'
  if (rule.freq === 'weekly' && !(rule.weekdays?.length)) return 'weekdays'
  if (rule.freq === 'monthly' && !(Number.isInteger(rule.day_of_month) && rule.day_of_month! >= 1 && rule.day_of_month! <= 31)) return 'day'
  if (!Number.isInteger(leadHours) || leadHours < 1 || leadHours > 24 * 14) return 'lead'
  return null
}

/** Switching frequency keeps what still applies and adds what the new one needs. */
export function withFreq(rule: RecurrenceRule, freq: RecurrenceRule['freq'], start: Date): RecurrenceRule {
  const base = { freq, interval: rule.interval, time: rule.time, tz: rule.tz }
  if (freq === 'weekly') return { ...base, weekdays: rule.weekdays?.length ? rule.weekdays : [(start.getDay() + 6) % 7] }
  if (freq === 'monthly') return { ...base, day_of_month: rule.day_of_month ?? start.getDate() }
  return base
}

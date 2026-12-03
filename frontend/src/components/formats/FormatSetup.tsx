import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import {
  CalendarCheck, Gavel, GraduationCap, Handshake, Lightbulb, ListOrdered, MessagesSquare, RefreshCcw, Siren, Vote, X, Plus, type LucideIcon,
} from 'lucide-react'
import { num } from '../../lib/format'
import type { Effort, FormatName, FormatSpec } from '../../types'
import { Button, Field, IconButton, Input, Select, Textarea, cn } from '../ui'

export const FORMAT_ORDER: FormatName[] = [
  'decision', 'governance', 'incident', 'brainstorm', 'status', 'prioritization', 'alignment', 'learning', 'retro', 'conversation_prep',
]
export const FORMAT_ICON: Record<FormatName, LucideIcon> = {
  decision: Gavel, governance: Vote, incident: Siren, brainstorm: Lightbulb, status: CalendarCheck, prioritization: ListOrdered,
  alignment: Handshake, retro: RefreshCcw, conversation_prep: MessagesSquare, learning: GraduationCap,
}
/** Formats that run the decision protocol and take decisions up front. */
export const DECISION_FORMATS: FormatName[] = ['decision', 'governance', 'incident']
export const usesDecisions = (f: FormatName) => DECISION_FORMATS.includes(f)

/** The format list, with what each one produces. The list comes from GET /api/formats. */
export function FormatPicker({ formats, value, onChange }: { formats: FormatSpec[]; value: FormatName; onChange: (f: FormatName) => void }) {
  const { t } = useTranslation()
  const name = useId()
  const sorted = [...formats].sort((a, b) => FORMAT_ORDER.indexOf(a.name) - FORMAT_ORDER.indexOf(b.name))
  return (
    <div role="radiogroup" aria-label={t('formats.picker.label')} className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3" data-testid="format-picker">
      {sorted.map((f) => {
        const Icon = FORMAT_ICON[f.name] ?? Gavel
        const on = f.name === value
        return (
          <label
            key={f.name} data-testid={`format-${f.name}`}
            className={cn(
              'relative flex cursor-pointer gap-3 rounded-lg border bg-panel px-3 py-2.5 transition-colors',
              on ? 'border-fg shadow-panel ring-1 ring-fg' : 'border-border hover:border-border-strong hover:bg-hover',
            )}
          >
            <input type="radio" name={name} value={f.name} checked={on} onChange={() => onChange(f.name)} className="sr-only" />
            <span aria-hidden className={cn('mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border', on ? 'border-fg bg-fg text-bg' : 'border-border bg-subtle text-muted')}>
              <Icon className="h-4 w-4" strokeWidth={1.5} />
            </span>
            <span className="min-w-0">
              <span className="block text-base font-medium text-fg">{t(`formats.name.${f.name}`, { defaultValue: f.label })}</span>
              <span className="block text-sm text-muted">{t(`formats.produces.${f.name}`, { defaultValue: f.notes })}</span>
              <span className="mt-1 block text-xs text-faint tabular-nums">
                {t('formats.picker.rounds', { count: f.rounds.length })}
                {f.human_inputs.length > 0 && ` · ${f.human_inputs.map((h) => t(`formats.inputs.${h.replace(/[^a-z]/gi, '_')}`, { defaultValue: h })).join(', ')}`}
              </span>
            </span>
          </label>
        )
      })}
    </div>
  )
}

const EFFORTS: (Effort | 'auto')[] = ['auto', 'fast', 'standard', 'thorough']

/** Auto (from the stakes), fast, standard or thorough, with what each means. */
export function EffortSelect({ value, onChange }: { value: Effort | null; onChange: (e: Effort | null) => void }) {
  const { t } = useTranslation()
  const cur = value ?? 'auto'
  return (
    <div>
      <div role="radiogroup" aria-label={t('formats.effort.label')} className="inline-flex flex-wrap rounded-md border border-border-strong bg-panel p-0.5 shadow-panel" data-testid="effort">
        {EFFORTS.map((e) => (
          <button
            key={e} type="button" role="radio" aria-checked={cur === e} data-testid={`effort-${e}`} onClick={() => onChange(e === 'auto' ? null : e)}
            className={cn('h-7 rounded-sm px-3 text-sm pointer-coarse:h-11', cur === e ? 'bg-selected font-medium text-fg' : 'text-muted hover:text-fg')}
          >
            {t(`formats.effort.${e}`)}
          </button>
        ))}
      </div>
      <p className="mt-1.5 text-sm text-muted" aria-live="polite">{t(`formats.effort.${cur}Hint`)}</p>
    </div>
  )
}

export interface ItemRow { id: string; label: string; detail: string; cost: string }
export interface FormatConfigDraft {
  problem: string
  period: string
  briefing: string
  topic: string
  kind: '1:1' | 'feedback' | 'conflict' | 'other'
  items: ItemRow[]
  budget: string
  decider_id: string
  /** learning: the lessons and the pass mark. Quiz questions are written after the Extensyv starts. */
  modules: { title: string; body: string }[]
  pass_percent: string
  max_attempts: string
  draft_quiz: boolean
}
export const blankConfig = (): FormatConfigDraft => ({
  problem: '', period: '', briefing: '', topic: '', kind: '1:1', budget: '', decider_id: '',
  modules: [{ title: '', body: '' }], pass_percent: '70', max_attempts: '3', draft_quiz: true,
  items: [{ id: 'item-1', label: '', detail: '', cost: '' }, { id: 'item-2', label: '', detail: '', cost: '' }],
})

/** format_config for POST /api/extensyvs, as services/formats/__init__.py validate_config expects it. */
export function toFormatConfig(f: FormatName, c: FormatConfigDraft): Record<string, unknown> {
  switch (f) {
    case 'brainstorm': return c.problem.trim() ? { problem: c.problem.trim() } : {}
    case 'status':
    case 'retro': return { period: c.period.trim() }
    case 'alignment': return { briefing: c.briefing.trim() }
    case 'learning': return {
      modules: learningModules(c).map((m) => ({ title: m.title.trim(), body: m.body.trim() })),
      pass_percent: Number(c.pass_percent) || 70, max_attempts: Number(c.max_attempts) || 0, draft_quiz: c.draft_quiz,
    }
    case 'conversation_prep': return { kind: c.kind, topic: c.topic.trim() }
    case 'prioritization': {
      const items = c.items.filter((i) => i.label.trim()).map((i, n) => ({
        id: i.id.trim() || `item-${n + 1}`, label: i.label.trim(), detail: i.detail.trim(), ...(i.cost !== '' ? { cost: Number(i.cost) } : {}),
      }))
      return { items, ...(c.budget !== '' ? { budget: Number(c.budget) } : {}), ...(c.decider_id ? { decider_id: c.decider_id } : {}) }
    }
    default: return {}
  }
}

/** The lessons that have a title (a lesson with no body is still a lesson: it can say "see the attached policy"). */
export const learningModules = (c: Pick<FormatConfigDraft, 'modules'>) => c.modules.filter((m) => m.title.trim())
/** What a format needs before it can be created (mirrors validate_config). */
export function configReady(f: FormatName, c: FormatConfigDraft, objective: string): boolean {
  if (f === 'brainstorm') return !!(c.problem.trim() || objective.trim())
  if (f === 'alignment') return !!c.briefing.trim()
  if (f === 'learning') return learningModules(c).length > 0 && Number(c.pass_percent) >= 1 && Number(c.pass_percent) <= 100
  if (f === 'prioritization') return c.items.filter((i) => i.label.trim()).length >= 2
  return true
}

/** The inputs of one format: the problem, the period, the items and budget, the briefing, the topic. */
export function FormatConfigFields({ format, value: c, onChange, people, objective }: {
  format: FormatName; value: FormatConfigDraft; onChange: (patch: Partial<FormatConfigDraft>) => void
  people: { id: string; name: string }[]; objective: string
}) {
  const { t } = useTranslation()
  const setItem = (i: number, patch: Partial<ItemRow>) => onChange({ items: c.items.map((x, j) => (j === i ? { ...x, ...patch } : x)) })
  if (format === 'brainstorm') {
    return (
      <Field label={t('formats.config.problem')} hint={t('formats.config.problemHint')}>
        <Textarea rows={3} value={c.problem} onChange={(e) => onChange({ problem: e.target.value })} placeholder={objective || t('formats.config.problemPlaceholder')} data-testid="cfg-problem" maxLength={2000} />
      </Field>
    )
  }
  if (format === 'status' || format === 'retro') {
    return (
      <Field label={t('formats.config.period')} hint={t(format === 'status' ? 'formats.config.periodHintStatus' : 'formats.config.periodHintRetro')} optional>
        <Input value={c.period} onChange={(e) => onChange({ period: e.target.value })} placeholder={t('formats.config.periodPlaceholder')} data-testid="cfg-period" maxLength={200} />
      </Field>
    )
  }
  if (format === 'alignment') {
    return (
      <Field label={t('formats.config.briefing')} hint={t('formats.config.briefingHint')}>
        <Textarea rows={8} value={c.briefing} onChange={(e) => onChange({ briefing: e.target.value })} data-testid="cfg-briefing" maxLength={20000} />
      </Field>
    )
  }
  if (format === 'learning') {
    const setMod = (i: number, patch: Partial<{ title: string; body: string }>) => onChange({ modules: c.modules.map((m, j) => (j === i ? { ...m, ...patch } : m)) })
    return (
      <div className="space-y-4" data-testid="cfg-learning">
        <div>
          <div className="text-sm font-medium text-fg">{t('formats.config.modules')}</div>
          <p className="mt-0.5 text-sm text-muted">{t('formats.config.modulesHint')}</p>
          <div className="mt-2 space-y-3">
            {c.modules.map((m, i) => (
              <div key={i} className="space-y-2 rounded-lg border border-border p-3">
                <div className="flex items-center gap-2">
                  <Input aria-label={t('formats.config.moduleTitleN', { n: i + 1 })} placeholder={t('formats.config.moduleTitleN', { n: i + 1 })} value={m.title} maxLength={200}
                    onChange={(e) => setMod(i, { title: e.target.value })} data-testid={`cfg-module-${i}-title`} />
                  <IconButton aria-label={t('formats.config.removeModule', { n: i + 1 })} disabled={c.modules.length <= 1} onClick={() => onChange({ modules: c.modules.filter((_, j) => j !== i) })}>
                    <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                  </IconButton>
                </div>
                <Textarea rows={4} aria-label={t('formats.config.moduleBodyN', { n: i + 1 })} placeholder={t('formats.config.moduleBody')} value={m.body} maxLength={40000}
                  onChange={(e) => setMod(i, { body: e.target.value })} data-testid={`cfg-module-${i}-body`} />
              </div>
            ))}
          </div>
          <Button size="sm" variant="ghost" className="mt-2" disabled={c.modules.length >= 40} onClick={() => onChange({ modules: [...c.modules, { title: '', body: '' }] })}>
            <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('formats.config.addModule')}
          </Button>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label={t('formats.config.passPercent')}><Input type="number" min={1} max={100} value={c.pass_percent} onChange={(e) => onChange({ pass_percent: e.target.value })} className="tabular-nums" data-testid="cfg-pass" /></Field>
          <Field label={t('formats.config.maxAttempts')} hint={t('formats.config.maxAttemptsHint')}><Input type="number" min={0} max={20} value={c.max_attempts} onChange={(e) => onChange({ max_attempts: e.target.value })} className="tabular-nums" /></Field>
          <label className="flex items-start gap-2 pt-6 text-base text-fg"><input type="checkbox" checked={c.draft_quiz} onChange={(e) => onChange({ draft_quiz: e.target.checked })} className="mt-1 h-4 w-4 accent-accent" />
            <span>{t('formats.config.draftQuiz')}<span className="block text-sm text-muted">{t('formats.config.draftQuizHint')}</span></span></label>
        </div>
      </div>
    )
  }
  if (format === 'conversation_prep') {
    return (
      <div className="grid gap-4 sm:grid-cols-[12rem_minmax(0,1fr)]">
        <Field label={t('formats.config.kind')}>
          <Select value={c.kind} onChange={(e) => onChange({ kind: e.target.value as FormatConfigDraft['kind'] })} data-testid="cfg-kind">
            {(['1:1', 'feedback', 'conflict', 'other'] as const).map((k) => <option key={k} value={k}>{t(`formats.agenda.kinds.${k === '1:1' ? 'one' : k}`)}</option>)}
          </Select>
        </Field>
        <Field label={t('formats.config.topic')} hint={t('formats.config.topicHint')}>
          <Input value={c.topic} onChange={(e) => onChange({ topic: e.target.value })} placeholder={objective} data-testid="cfg-topic" maxLength={500} />
        </Field>
      </div>
    )
  }
  if (format === 'prioritization') {
    const total = c.items.reduce((n, i) => n + (Number(i.cost) || 0), 0)
    return (
      <div className="space-y-4">
        <div>
          <div className="text-sm font-medium text-fg">{t('formats.config.items')}</div>
          <p className="mt-0.5 text-sm text-muted">{t('formats.config.itemsHint')}</p>
          <div className="mt-2 hidden grid-cols-[minmax(0,2fr)_minmax(0,2fr)_8rem_2rem] gap-2 text-xs text-muted sm:grid" aria-hidden>
            <span>{t('formats.config.itemLabel')}</span><span>{t('formats.config.itemDetail')}</span><span className="text-right">{t('formats.config.itemCost')}</span><span />
          </div>
          <div className="mt-1.5 space-y-2" data-testid="cfg-items">
            {c.items.map((it, i) => (
              <div key={i} className="grid grid-cols-[minmax(0,1fr)_8rem_2rem] gap-2 sm:grid-cols-[minmax(0,2fr)_minmax(0,2fr)_8rem_2rem]">
                <Input aria-label={t('formats.config.itemLabelN', { n: i + 1 })} placeholder={t('formats.config.itemN', { n: i + 1 })} value={it.label} onChange={(e) => setItem(i, { label: e.target.value })} className="max-sm:col-span-3" data-testid={`cfg-item-${i}-label`} />
                <Input aria-label={t('formats.config.itemDetailN', { n: i + 1 })} value={it.detail} onChange={(e) => setItem(i, { detail: e.target.value })} className="max-sm:col-span-1" />
                <Input aria-label={t('formats.config.itemCostN', { n: i + 1 })} type="number" min={0} value={it.cost} onChange={(e) => setItem(i, { cost: e.target.value })} className="text-right tabular-nums" data-testid={`cfg-item-${i}-cost`} />
                <IconButton aria-label={t('formats.config.removeItem', { n: i + 1 })} disabled={c.items.length <= 2} onClick={() => onChange({ items: c.items.filter((_, j) => j !== i) })}>
                  <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                </IconButton>
              </div>
            ))}
          </div>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <Button size="sm" variant="ghost" disabled={c.items.length >= 50} onClick={() => onChange({ items: [...c.items, { id: `item-${c.items.length + 1}`, label: '', detail: '', cost: '' }] })}>
              <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('formats.config.addItem')}
            </Button>
            <span className="text-sm text-muted tabular-nums">{t('formats.config.totalCost', { total: num(total, { maximumFractionDigits: 0 }) })}</span>
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('formats.config.budget')} hint={t('formats.config.budgetHint')} optional>
            <Input type="number" min={0} value={c.budget} onChange={(e) => onChange({ budget: e.target.value })} className="tabular-nums" data-testid="cfg-budget" />
          </Field>
          <Field label={t('formats.config.decider')} hint={t('formats.config.deciderHint')}>
            <Select value={c.decider_id} onChange={(e) => onChange({ decider_id: e.target.value })}>
              <option value="">{t('formats.config.deciderOwner')}</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Field>
        </div>
      </div>
    )
  }
  return null
}

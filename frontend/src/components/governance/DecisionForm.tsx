import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Plus, Scale, Trash2, X } from 'lucide-react'
import { DEFAULT_SUPERMAJORITY, VOTE_RULES, ruleSummary } from '../../lib/governance'
import type { DecisionInput, Option, VoteRule } from '../../types'
import { Button, Field, IconButton, Input, Select, Textarea, cn } from '../ui'

export interface OptionRow { label: string; amount: string; term: string; detail: string }
export interface DecisionDraft {
  title: string
  description: string
  type: string
  decider: string
  options: OptionRow[]
  rule: VoteRule
  /** percent, e.g. "66.7" */
  threshold: string
  approvers: string[]
  vetoes: string[]
  quorumMode: 'none' | 'count' | 'share'
  quorum: string
  voters: string[]
  notice: string
  votingDeadline: string
}
export interface Person { id: string; name: string; informed?: boolean }

export const blankOption = (): OptionRow => ({ label: '', amount: '', term: '', detail: '' })
export const blankDecision = (decider: string, rule: VoteRule = 'single'): DecisionDraft => ({
  title: '', description: '', type: 'approval', decider, options: [blankOption(), blankOption()], rule,
  threshold: String(Math.round(DEFAULT_SUPERMAJORITY * 1000) / 10), approvers: [], vetoes: [], quorumMode: 'none', quorum: '',
  voters: [], notice: '', votingDeadline: '',
})

export const isReady = (d: DecisionDraft) => !!d.title.trim() && d.options.some((o) => o.label.trim())
  && (d.rule !== 'approvers' || d.approvers.length > 0)

/** The request body for POST /api/extensyvs (decisions[]) and POST /api/extensyvs/{id}/decisions. */
export function toDecisionInput(d: DecisionDraft): DecisionInput {
  const options = d.options.filter((o) => o.label.trim()).map((o, i): Partial<Option> => ({
    id: `opt-${i + 1}`, label: o.label.trim(), detail: o.detail.trim(),
    ...(o.amount ? { amount: Number(o.amount) } : {}), ...(o.term ? { term_months: Number(o.term) } : {}),
  }))
  const base: DecisionInput = {
    title: d.title.trim(), description: d.description.trim(), decision_type: d.type, decider_id: d.decider || null, options,
  }
  if (d.rule === 'single') return base
  const quorum = d.quorumMode === 'none' || !d.quorum ? null
    : d.quorumMode === 'share' ? Math.min(1, Number(d.quorum) / 100) : Math.max(2, Math.round(Number(d.quorum)))
  return {
    ...base, rule: d.rule,
    threshold: d.rule === 'supermajority' && d.threshold ? Number(d.threshold) / 100 : null,
    approver_ids: d.rule === 'approvers' ? d.approvers : [],
    veto_ids: d.vetoes, voters: d.voters, quorum,
    notice_hours: d.notice ? Number(d.notice) : 0,
    voting_deadline: d.votingDeadline ? new Date(d.votingDeadline).toISOString() : null,
  }
}

/** Toggle chips for picking people (voters, approvers, veto holders). */
function PeoplePicker({ label, hint, people, value, onChange, testid }: {
  label: string; hint?: string; people: Person[]; value: string[]; onChange: (v: string[]) => void; testid: string
}) {
  const id = useId()
  return (
    <div role="group" aria-labelledby={id} data-testid={testid}>
      <div id={id} className="mb-1.5 text-sm font-medium text-fg">{label}</div>
      <div className="flex flex-wrap gap-1.5">
        {people.map((p) => {
          const on = value.includes(p.id)
          return (
            <button
              key={p.id} type="button" aria-pressed={on} onClick={() => onChange(on ? value.filter((x) => x !== p.id) : [...value, p.id])}
              className={cn(
                'inline-flex h-7 items-center rounded-md border px-2.5 text-sm transition-colors pointer-coarse:h-11',
                on ? 'border-fg bg-selected font-medium text-fg' : 'border-border-strong bg-panel text-muted hover:text-fg',
              )}
            >
              {p.name}
            </button>
          )
        })}
      </div>
      {hint && <p className="mt-1.5 text-sm text-muted">{hint}</p>}
    </div>
  )
}

/** One decision: the question, its options, and how it is decided (one decider, or a voting rule). */
export default function DecisionForm({ value: d, onChange, people, index, onRemove, governance }: {
  value: DecisionDraft; onChange: (patch: Partial<DecisionDraft>) => void; people: Person[]; index: number
  onRemove?: () => void
  /** show the voting rules (the governance format, or any decision added later) */
  governance: boolean
}) {
  const { t } = useTranslation()
  const nameOf = (uid: string) => people.find((p) => p.id === uid)?.name ?? uid
  const setOption = (k: number, patch: Partial<OptionRow>) => onChange({ options: d.options.map((o, j) => (j === k ? { ...o, ...patch } : o)) })
  const voters = people.filter((p) => !p.informed)
  const rollNames = (d.voters.length ? d.voters : voters.map((p) => p.id)).map(nameOf)
  const quorum = d.quorumMode === 'none' || !d.quorum ? null : d.quorumMode === 'share' ? Number(d.quorum) / 100 : Number(d.quorum)
  const summary = ruleSummary({
    rule: d.rule, threshold: d.threshold ? Number(d.threshold) / 100 : null, voters: rollNames,
    approvers: d.approvers.map(nameOf), vetoes: d.vetoes.map(nameOf), quorum, notice_hours: Number(d.notice) || 0, decider: nameOf(d.decider),
  }, t)
  const p = `d${index}`
  return (
    <fieldset className="space-y-4 rounded-md border border-border p-4" data-testid={`decision-${index}`}>
      <legend className="-ml-1 px-1 text-sm font-medium text-fg">{t('setup.decision.legend', { n: index + 1 })}</legend>
      {onRemove && (
        <div className="-mt-2 flex justify-end">
          <Button size="sm" variant="ghost" onClick={onRemove}><Trash2 aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('common.remove')}</Button>
        </div>
      )}
      <Field label={t('setup.decision.title')}><Input data-testid={`${p}-title`} value={d.title} onChange={(e) => onChange({ title: e.target.value })} placeholder={t('setup.decision.titlePlaceholder')} /></Field>
      <Field label={t('setup.decision.description')} hint={t('setup.decision.descriptionHint')}>
        <Textarea rows={2} value={d.description} onChange={(e) => onChange({ description: e.target.value })} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t('setup.decision.type')}>
          <Select value={d.type} onChange={(e) => onChange({ type: e.target.value })}>
            {['approval', 'vote', 'prioritization', 'resource', 'other'].map((x) => <option key={x} value={x}>{t(`setup.decision.types.${x}`)}</option>)}
          </Select>
        </Field>
        {governance ? (
          <Field label={t('governance.form.rule')}>
            <Select value={d.rule} onChange={(e) => onChange({ rule: e.target.value as VoteRule })} data-testid={`${p}-rule`}>
              {VOTE_RULES.map((r) => <option key={r} value={r}>{t(`governance.rule.${r}`)}</option>)}
            </Select>
          </Field>
        ) : (
          <Field label={t('setup.decision.decider')} hint={t('setup.decision.deciderHint')}>
            <Select value={d.decider} onChange={(e) => onChange({ decider: e.target.value })}>
              {people.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </Select>
          </Field>
        )}
      </div>

      {governance && (
        <div className="space-y-4 rounded-md bg-subtle/60 p-3">
          {d.rule === 'single' && (
            <Field label={t('setup.decision.decider')} hint={t('setup.decision.deciderHint')}>
              <Select value={d.decider} onChange={(e) => onChange({ decider: e.target.value })}>
                {people.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </Select>
            </Field>
          )}
          {d.rule !== 'single' && (
            <>
              {d.rule === 'supermajority' && (
                <Field label={t('governance.form.threshold')} hint={t('governance.form.thresholdHint')}>
                  <Input type="number" min={50.1} max={100} step={0.1} value={d.threshold} onChange={(e) => onChange({ threshold: e.target.value })} className="max-w-[8rem] tabular-nums" data-testid={`${p}-threshold`} />
                </Field>
              )}
              {d.rule === 'approvers' && (
                <PeoplePicker label={t('governance.form.approvers')} hint={t('governance.form.approversHint')} people={voters} value={d.approvers} onChange={(v) => onChange({ approvers: v })} testid={`${p}-approvers`} />
              )}
              <PeoplePicker label={t('governance.form.voters')} hint={t('governance.form.votersHint')} people={voters} value={d.voters} onChange={(v) => onChange({ voters: v })} testid={`${p}-voters`} />
              <PeoplePicker label={t('governance.form.veto')} hint={t('governance.form.vetoHint')} people={voters} value={d.vetoes} onChange={(v) => onChange({ vetoes: v })} testid={`${p}-veto`} />
              <div className="grid gap-4 sm:grid-cols-3">
                <Field label={t('governance.form.quorum')}>
                  <Select value={d.quorumMode} onChange={(e) => onChange({ quorumMode: e.target.value as DecisionDraft['quorumMode'] })}>
                    <option value="none">{t('governance.form.quorumNone')}</option>
                    <option value="count">{t('governance.form.quorumCount')}</option>
                    <option value="share">{t('governance.form.quorumShare')}</option>
                  </Select>
                </Field>
                {d.quorumMode !== 'none' && (
                  <Field label={d.quorumMode === 'count' ? t('governance.form.quorumVotes') : t('governance.form.quorumPercent')}>
                    <Input type="number" min={1} value={d.quorum} onChange={(e) => onChange({ quorum: e.target.value })} className="tabular-nums" />
                  </Field>
                )}
                <Field label={t('governance.form.notice')} hint={t('governance.form.noticeHint')}>
                  <Input type="number" min={0} value={d.notice} onChange={(e) => onChange({ notice: e.target.value })} className="tabular-nums" placeholder="0" />
                </Field>
              </div>
              <Field label={t('governance.form.votingDeadline')} hint={t('governance.form.votingDeadlineHint')} optional>
                <Input type="datetime-local" value={d.votingDeadline} onChange={(e) => onChange({ votingDeadline: e.target.value })} className="max-w-xs" />
              </Field>
            </>
          )}
          <p className="flex items-start gap-2 text-sm text-fg" data-testid={`${p}-rule-summary`} aria-live="polite">
            <Scale aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />{summary}
          </p>
        </div>
      )}

      <div>
        <div className="text-sm font-medium text-fg">{t('setup.decision.options')}</div>
        <p className="mt-0.5 text-sm text-muted">{t('setup.decision.optionsHint')}</p>
        <div className="mt-2 hidden grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)_2rem] gap-2 text-xs text-muted sm:grid" aria-hidden>
          <span>{t('setup.decision.label')}</span><span className="text-right">{t('setup.decision.perYear')}</span><span className="text-right">{t('setup.decision.term')}</span><span />
        </div>
        <div className="mt-1.5 space-y-2">
          {d.options.map((o, k) => (
            <div key={k} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_2rem] gap-2 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)_2rem]">
              <Input placeholder={t('setup.decision.optionN', { n: k + 1 })} aria-label={t('setup.decision.optionLabel', { n: k + 1 })} className="col-span-3 sm:col-span-1" data-testid={`${p}-o${k}-label`} value={o.label} onChange={(e) => setOption(k, { label: e.target.value })} />
              <Input placeholder="240000" aria-label={t('setup.decision.optionAmount', { n: k + 1 })} type="number" className="text-right tabular-nums" value={o.amount} onChange={(e) => setOption(k, { amount: e.target.value })} />
              <Input placeholder="12" aria-label={t('setup.decision.optionTerm', { n: k + 1 })} type="number" className="text-right tabular-nums" value={o.term} onChange={(e) => setOption(k, { term: e.target.value })} />
              <IconButton aria-label={t('setup.decision.removeOption', { n: k + 1 })} disabled={d.options.length <= 1} onClick={() => onChange({ options: d.options.filter((_, j) => j !== k) })}>
                <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
              </IconButton>
            </div>
          ))}
        </div>
        <Button size="sm" variant="ghost" className="mt-2" onClick={() => onChange({ options: [...d.options, blankOption()] })}>
          <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('setup.decision.addOption')}
        </Button>
      </div>
    </fieldset>
  )
}

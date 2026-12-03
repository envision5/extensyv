import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router-dom'
import { CalendarDays, ChevronLeft, ChevronRight, Plus, Scale, X } from 'lucide-react'
import { api, isMissing, optional, useMyId } from '../api/client'
import {
  Avatar, Badge, Button, ButtonLink, Checkbox, ErrorNote, Field, IconButton, Input, Notice, PageHeader, Panel, PanelHeader, Section,
  Select, Skeleton, Switch, Textarea, cn, useToast,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import DecisionForm, { blankDecision, isReady, toDecisionInput, type DecisionDraft } from '../components/governance/DecisionForm'
import {
  EffortSelect, FormatConfigFields, FormatPicker, blankConfig, configReady, toFormatConfig, usesDecisions, type FormatConfigDraft,
} from '../components/formats/FormatSetup'
import { constraintLabel, formatLabel, money } from '../lib/format'
import { locale } from '../i18n'
import { DescribePanel } from '../components/setup/DescribePanel'
import { RepeatControl, type Repeat } from '../components/setup/RepeatControl'
import { SeriesList } from '../components/setup/SeriesList'
import { SaveTemplate, TemplateList } from '../components/setup/Templates'
import { Stepper } from '../components/setup/Stepper'
import { furthestOpen, stepsFor, type StepKey } from '../lib/wizard'
import { AgentModelSection } from '../components/ai/AgentModelPicker'
import { acceptSuggestions, configFromDraft, decisionsFromDraft, invitesFromDraft, ruleError } from '../lib/setup'
import type { Authority, CalendarDraft, Constraint, ConstraintKind, Effort, FormatName, SetupDraft } from '../types'

function localInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

const KINDS: ConstraintKind[] = ['approval_above', 'required_signoff', 'max_amount', 'max_term_months', 'field_max', 'field_min', 'field_required', 'rule']

/** The constraint editor: every kind the runtime checks (orchestrator/constraints.py), and the owner's qualitative rule. */
function ConstraintEditor({ value, onChange, users, me }: {
  value: Constraint[]; onChange: (c: Constraint[]) => void; users: { id: string; name: string }[]; me: string
}) {
  const { t } = useTranslation()
  const [kind, setKind] = useState<ConstraintKind>('approval_above')
  const [num, setNum] = useState('')
  const [approver, setApprover] = useState('')
  const [role, setRole] = useState('legal')
  const [field, setField] = useState('')
  const [fvalue, setFvalue] = useState('')
  const [text, setText] = useState('')
  const nameOf = (id: string) => users.find((u) => u.id === id)?.name ?? id
  const fieldOk = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(field) && !['id', 'label', 'detail'].includes(field)
  const build = (): Constraint | null => {
    const n = Number(num)
    switch (kind) {
      case 'max_amount':
      case 'max_term_months': return num !== '' && n >= 0 ? { kind, label: '', params: { max: n } } : null
      case 'approval_above': return num !== '' && n >= 0 ? { kind, label: '', params: { amount: n, approver_id: approver || me } } : null
      case 'required_signoff': return role.trim() ? { kind, label: '', params: { role: role.trim() } } : null
      case 'field_max': return fieldOk && num !== '' ? { kind, label: '', params: { field, max: n } } : null
      case 'field_min': return fieldOk && num !== '' ? { kind, label: '', params: { field, min: n } } : null
      case 'field_required': {
        if (!fieldOk) return null
        const v = fvalue.trim()
        const parsed = v === '' ? undefined : v === 'true' ? true : v === 'false' ? false : Number.isFinite(Number(v)) ? Number(v) : v
        return { kind, label: '', params: parsed === undefined ? { field } : { field, value: parsed } }
      }
      case 'rule': return text.trim() && text.trim().length <= 500 ? { kind, label: '', params: { text: text.trim() } } : null
    }
  }
  const add = () => {
    const c = build()
    if (!c) return
    c.label = kind === 'approval_above'
      ? t('setup.constraint.label.approval_above', { amount: money(Number(c.params.amount)), who: nameOf(String(c.params.approver_id)) })
      : constraintLabel(c)
    onChange([...value, c]); setNum(''); setField(''); setFvalue(''); setText('')
  }
  const numeric = ['max_amount', 'max_term_months', 'approval_above', 'field_max', 'field_min'].includes(kind)
  return (
    <div>
      {value.length > 0 && (
        <ul className="mb-4 divide-y divide-border rounded-md border border-border" data-testid="constraint-list">
          {value.map((c, i) => (
            <li key={i} className="flex min-h-9 items-center justify-between gap-3 py-1 pr-1 pl-3 text-base">
              <span className="flex min-w-0 items-center gap-2">
                <Scale aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
                <span className="min-w-0">{c.label}</span>
                {c.kind === 'rule' && <Badge dot={false}>{t('setup.constraint.judged')}</Badge>}
              </span>
              <IconButton size="sm" aria-label={t('setup.constraint.remove', { label: c.label })} onClick={() => onChange(value.filter((_, j) => j !== i))}>
                <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
              </IconButton>
            </li>
          ))}
        </ul>
      )}
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
        <Field label={t('setup.constraint.kind')}>
          <Select value={kind} onChange={(e) => setKind(e.target.value as ConstraintKind)} data-testid="constraint-kind">
            {KINDS.map((k) => <option key={k} value={k}>{t(`setup.constraint.kinds.${k}`)}</option>)}
          </Select>
        </Field>
        {kind === 'required_signoff' && <Field label={t('setup.constraint.role')}><Input value={role} onChange={(e) => setRole(e.target.value)} /></Field>}
        {kind === 'rule' && (
          <Field label={t('setup.constraint.ruleText')} className="sm:col-span-2">
            <Input value={text} onChange={(e) => setText(e.target.value)} maxLength={500} placeholder={t('setup.constraint.rulePlaceholder')} data-testid="constraint-rule" />
          </Field>
        )}
        {(kind === 'field_max' || kind === 'field_min' || kind === 'field_required') && (
          <Field label={t('setup.constraint.field')}>
            <Input value={field} onChange={(e) => setField(e.target.value)} placeholder="exit_clause" className="font-mono" aria-invalid={field !== '' && !fieldOk} data-testid="constraint-field" />
          </Field>
        )}
        {numeric && (
          <Field label={kind === 'max_term_months' ? t('setup.constraint.months') : kind === 'field_max' ? t('setup.constraint.max') : kind === 'field_min' ? t('setup.constraint.min') : t('setup.constraint.amount')}>
            <Input type="number" min={0} value={num} onChange={(e) => setNum(e.target.value)} data-testid="constraint-value" className="tabular-nums" />
          </Field>
        )}
        {kind === 'field_required' && (
          <Field label={t('setup.constraint.value')} optional>
            <Input value={fvalue} onChange={(e) => setFvalue(e.target.value)} placeholder="true" />
          </Field>
        )}
        {kind === 'approval_above' && (
          <Field label={t('setup.constraint.approver')}>
            <Select value={approver || me} onChange={(e) => setApprover(e.target.value)}>
              {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
            </Select>
          </Field>
        )}
        {(kind === 'max_amount' || kind === 'max_term_months' || kind === 'required_signoff') && <div className="max-sm:hidden" />}
        {(kind === 'field_max' || kind === 'field_min') && <div className="max-sm:hidden" />}
        <Button onClick={add} disabled={!build()} data-testid="add-constraint"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('common.add')}</Button>
      </div>
      <p className="mt-2 text-sm text-muted">{t(`setup.constraint.help.${kind}`)}</p>
    </div>
  )
}

/** A stepwise form: format first, then the Extensyv one step at a time (lib/wizard.ts), with a live summary on the right and the
 * create button on the last step. A step opens only when the ones before it have what they require.
 * Opened from a calendar event, it arrives prefilled (location.state.draft). */
export default function Setup() {
  const { t } = useTranslation()
  const me = useMyId()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const draft = (useLocation().state as { draft?: CalendarDraft } | null)?.draft
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const formats = useQuery({ queryKey: ['formats'], queryFn: api.formats, staleTime: 300_000, ...optional })
  useBreadcrumbs([{ label: t('nav.extensyvs'), to: '/extensyvs' }, { label: t('setup.title') }])

  const [step, setStep] = useState<StepKey>('format')
  const [seen, setSeen] = useState<ReadonlySet<StepKey>>(new Set<StepKey>(['format']))  // steps the person has opened: only those get a tick
  const [format, setFormat] = useState<FormatName>(draft?.format ?? 'decision')
  const [effort, setEffort] = useState<Effort | null>(null)
  const [config, setConfig] = useState<FormatConfigDraft>(blankConfig)
  const [title, setTitle] = useState(draft?.title ?? '')
  const [objective, setObjective] = useState(draft?.objective ?? '')
  const [agenda, setAgenda] = useState((draft?.agenda ?? []).join('\n'))
  const [start, setStart] = useState(() => localInput(draft?.start_time ? new Date(draft.start_time) : new Date(Date.now() + 30 * 60_000)))
  const org = useQuery({ queryKey: ['org'], queryFn: api.org, ...optional })
  const orgDefaults = org.data?.defaults
  const [chosenDuration, setDuration] = useState<number | null>(draft?.duration_minutes ?? null)  // null: not chosen, so the organization's default
  const duration = chosenDuration ?? orgDefaults?.setup_default_duration_minutes ?? 30
  const leadHours = orgDefaults?.setup_default_lead_hours ?? 24
  const [constraints, setConstraints] = useState<Constraint[]>([])
  const [invitees, setInvitees] = useState<Record<string, Authority | ''>>(() => Object.fromEntries((draft?.invitees ?? []).map((i) => [i.user_id, i.authority_level])))
  const [guestEmails, setGuestEmails] = useState<string[]>(draft?.unmatched_attendees ?? [])
  const [decisions, setDecisions] = useState<DecisionDraft[]>([blankDecision(me)])

  const [repeat, setRepeat] = useState<Repeat | null>(null)
  const [shadow, setShadow] = useState(false)
  const [agentModel, setAgentModel] = useState<string | null>(null)  // the model for the owner's own agent
  const [live, setLive] = useState<string | null>(null)  // the assistant's advice to talk live, kept in view after the draft is applied
  const series = useQuery({ queryKey: ['series'], queryFn: api.series, ...optional })
  const templates = useQuery({ queryKey: ['templates'], queryFn: api.templates, ...optional })
  const decisionFormat = usesDecisions(format)
  const participants = useMemo(() => [me, ...Object.entries(invitees).filter(([, v]) => v).map(([k]) => k)], [me, invitees])
  const directory = (users.data ?? []).filter((u) => !u.guest)
  const nameOf = (id: string) => users.data?.find((u) => u.id === id)?.name ?? id
  const people = participants.map((id) => ({ id, name: nameOf(id), informed: invitees[id] === 'informed' }))

  /** What POST /api/extensyvs takes. Templates and the first occurrence of a series are made from the same body. */
  const body = () => ({
    title: title.trim(), objective: objective.trim(), agenda: agenda.split('\n').map((s) => s.trim()).filter(Boolean),
    constraints: decisionFormat ? constraints : [], start_time: new Date(start).toISOString(), duration_minutes: duration,
    invitees: Object.entries(invitees).filter(([, v]) => v).map(([user_id, v]) => ({ user_id, authority_level: v as Authority })),
    decisions: decisionFormat ? decisions.filter(isReady).map(toDecisionInput) : [],
    format, effort, format_config: toFormatConfig(format, config),
    shadow: decisionFormat && shadow,
    agent_model_id: agentModel,
  })
  const repeating = repeat && !(decisionFormat && shadow) ? repeat : null  // a shadow Extensyv does not come back
  const repeatError = repeating ? ruleError(repeating.rule, repeating.leadHours) : null
  const create = useMutation({
    mutationFn: async () => {
      const m = await api.createExtensyv(body())
      const failed: string[] = []
      for (const email of guestEmails) {
        try { await api.inviteGuest(m.id, { email, authority_level: 'consulted' }) } catch { failed.push(email) }
      }
      let seriesFailed = false
      if (repeating) {  // the series continues after this one: it starts from this Extensyv, so nothing is created twice
        try { await api.createSeries({ extensyv_id: m.id, rule: repeating.rule, lead_hours: repeating.leadHours }) } catch { seriesFailed = true }
      }
      return { m, failed, seriesFailed }
    },
    onSuccess: ({ m, failed, seriesFailed }) => {
      qc.invalidateQueries({ queryKey: ['extensyvs'] })
      qc.invalidateQueries({ queryKey: ['series'] })
      if (failed.length) toast(t('setup.guestsFailed', { emails: failed.join(', ') }), 'danger')
      if (seriesFailed) toast(t('setup.repeat.failed'), 'danger')
      nav(`/extensyvs/${m.id}`)
    },
  })
  /** Fill the form from a draft. Suggested limits come in only when ticked; the owner still reads and edits everything. */
  const applyDraft = (d: SetupDraft, ticked: ReadonlySet<number>) => {
    setFormat(d.format); setTitle(d.title); setObjective(d.objective); setAgenda(d.agenda.join('\n')); setDuration(d.duration_minutes)
    if (d.start_time) setStart(localInput(new Date(d.start_time)))
    setInvitees(invitesFromDraft(d)); setGuestEmails([])
    setConfig(configFromDraft(d, blankConfig())); setDecisions(decisionsFromDraft(d, me))
    setConstraints(acceptSuggestions(d.suggested_constraints, ticked, []))
    setLive(d.live_recommended ? d.live_reason : null)
    if (d.suggested_rule) setRepeat({ rule: d.suggested_rule, leadHours })
    setStep('basics'); setSeen((s) => new Set(s).add('basics'))  // the draft is a starting point: read it from the first step on
  }
  const setDecision = (i: number, patch: Partial<DecisionDraft>) => setDecisions(decisions.map((d, j) => (j === i ? { ...d, ...patch } : d)))
  const readyDecisions = decisions.filter(isReady)
  const steps = stepsFor(decisionFormat)
  const ok: Record<string, boolean> = {
    basics: title.trim().length > 0 && !!start, inputs: configReady(format, config, objective), people: participants.length > 1, decisions: readyDecisions.length > 0,
  }
  const canCreate = ok.basics && (decisionFormat ? ok.decisions : ok.inputs) && !repeatError
  /** What each step needs before Continue works. A step missing from this list needs nothing. */
  const valid: Partial<Record<StepKey, boolean>> = { basics: ok.basics, inputs: ok.inputs, decisions: ok.decisions, options: !repeatError }
  const open = furthestOpen(steps, valid)
  const at = Math.max(0, steps.indexOf(step))
  const last = at === steps.length - 1
  const go = (k: StepKey) => {
    const i = steps.indexOf(k)
    if (i < 0 || i > open) return
    setStep(k); setSeen((s) => new Set(s).add(k))
  }
  const why = valid[step] === false ? (step === 'inputs' ? t(`setup.wizard.needs.inputs.${format}`) : t(`setup.wizard.needs.${step}`)) : null
  const stepItems = steps.map((k, i) => ({
    key: k, label: t(`setup.wizard.steps.${k}`), locked: i > open,
    done: seen.has(k) && k !== 'review' && valid[k] !== false && (k !== 'people' || ok.people),
  }))
  // moving between steps puts focus on the new step and brings the stepper into view
  const shown = useRef(step)  // compared with the step rather than "first run", because StrictMode runs effects twice in development
  const top = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (shown.current === step) return
    shown.current = step
    document.getElementById(`setup-step-${step}`)?.focus({ preventScroll: true })
    top.current?.scrollIntoView?.({ block: 'start' })
  }, [step])
  /** All steps stay mounted and the other ones are hidden, so what was typed in a step survives going back and forth. */
  const panel = (k: StepKey, children: ReactNode) => (
    <div key={k} id={`setup-step-${k}`} hidden={step !== k} tabIndex={-1} className="space-y-4 outline-none" data-testid={`panel-${k}`}>{children}</div>
  )
  const startDate = new Date(start)
  const formatList = formats.data ?? []
  const optionBits = [decisionFormat && shadow ? t('setup.shadow.label') : null, repeating ? t('setup.repeat.label') : null, agentModel].filter(Boolean)
  const summary: [string, ReactNode][] = [
    [t('setup.section.format'), <span key="f">{formatLabel(format)} · {t(`formats.effort.${effort ?? 'auto'}`)}</span>],
    [t('setup.field.title'), <span key="t" className={cn('font-medium', title ? 'text-fg' : 'text-faint')}>{title || t('setup.untitled')}</span>],
    [t('setup.starts'), <span key="s" className="tabular-nums">{Number.isNaN(startDate.getTime()) ? '—' : startDate.toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' })} · {t('common.minutes', { count: duration })}</span>],
    ...(decisionFormat && constraints.length > 0 ? [[t('setup.section.constraints'), <span key="c">{constraints.map((c) => c.label).join(' · ')}</span>] as [string, ReactNode]] : []),
    [t('setup.section.people'), <span key="p">{participants.map(nameOf).join(', ')}{guestEmails.length > 0 && ` + ${t('setup.guestsN', { count: guestEmails.length })}`}</span>],
    ...(decisionFormat ? [[t('setup.section.decisions'), <span key="d">{readyDecisions.map((d) => d.title).join(' · ') || <span className="text-faint">{t('setup.noneYet')}</span>}</span>] as [string, ReactNode]] : []),
    ...(optionBits.length > 0 ? [[t('setup.section.options'), <span key="o">{optionBits.join(' · ')}</span>] as [string, ReactNode]] : []),
  ]

  return (
    <div>
      <PageHeader
        title={t('setup.title')}
        meta={<span>{t('setup.lead')}</span>}
        actions={<ButtonLink to="/extensyvs" variant="ghost">{t('common.cancel')}</ButtonLink>}
      />
      {draft && (
        <Notice tone="info" className="mb-4" icon>
          <span className="inline-flex items-center gap-1.5"><CalendarDays aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('setup.fromCalendar', { title: draft.title })}</span>
          {draft.format_reason && <span className="text-muted"> {t('setup.formatReason', { format: formatLabel(draft.suggested_format), reason: draft.format_reason })}</span>}
        </Notice>
      )}
      {live && (
        <Notice tone="warning" className="mb-4" data-testid="live-advice">
          <strong className="font-medium">{t('setup.describe.live')}</strong> {live}
        </Notice>
      )}
      <div ref={top} className="mb-6 scroll-mt-4">
        <Stepper steps={stepItems} current={step} onSelect={go} />
        <p className="sr-only" role="status">{t('setup.wizard.stepOf', { current: at + 1, total: steps.length })}: {stepItems[at]?.label}</p>
      </div>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <form className="min-w-0 space-y-6" onSubmit={(e) => e.preventDefault()}>
          {panel('format', <>
            {!draft && (
              <Panel className="p-5">
                <Section title={t('setup.describe.title')} description={t('setup.describe.lead')}>
                  <DescribePanel onApply={applyDraft} />
                </Section>
              </Panel>
            )}
            <Panel className="p-5">
              <Section title={t('setup.section.format')} description={t('setup.section.formatHint')}>
                {formats.isPending && <div className="grid gap-2 sm:grid-cols-3">{[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-20 rounded-lg" />)}</div>}
                {isMissing(formats.error) && <p className="text-sm text-muted">{t('setup.formatsMissing')}</p>}
                {formatList.length > 0 && <FormatPicker formats={formatList} value={format} onChange={(f) => {
                  setFormat(f)
                  if (f === 'governance') setDecisions(decisions.map((d) => (d.rule === 'single' ? { ...d, rule: 'majority' } : d)))
                }} />}
                <div className="mt-5">
                  <div className="mb-1.5 text-sm font-medium text-fg">{t('formats.effort.label')}</div>
                  <EffortSelect value={effort} onChange={setEffort} />
                </div>
              </Section>
            </Panel>
            {((series.data?.length ?? 0) > 0 || (templates.data?.length ?? 0) > 0) && (
              <Panel className="p-5">
                <Section title={t('setup.saved.title')} description={t('setup.saved.lead')}>
                  <div className="space-y-5">
                    <SeriesList />
                    <TemplateList />
                  </div>
                </Section>
              </Panel>
            )}
          </>)}

          {panel('basics', (
            <Panel className="p-5">
              <Section title={t('setup.section.basics')} description={t('setup.section.basicsHint')}>
                <div className="space-y-4">
                  <Field label={t('setup.field.title')}><Input data-testid="title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder={t('setup.field.titlePlaceholder')} required /></Field>
                  <Field label={t('setup.field.objective')} hint={t('setup.field.objectiveHint')}><Textarea rows={2} value={objective} onChange={(e) => setObjective(e.target.value)} placeholder={t('setup.field.objectivePlaceholder')} data-testid="objective" /></Field>
                  <Field label={t('setup.field.agenda')} hint={t('setup.field.agendaHint')} optional><Textarea value={agenda} onChange={(e) => setAgenda(e.target.value)} /></Field>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label={t('setup.field.start')} hint={t('setup.field.startHint')}><Input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} data-testid="start" /></Field>
                    <Field label={t('setup.field.duration')}><Input type="number" min={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} className="tabular-nums" /></Field>
                  </div>
                </div>
              </Section>
            </Panel>
          ))}

          {decisionFormat && panel('constraints', (
            <Panel className="p-5">
              <Section title={t('setup.section.constraints')} description={t('setup.section.constraintsHint')}>
                <ConstraintEditor value={constraints} onChange={setConstraints} users={directory.map((u) => ({ id: u.id, name: u.name }))} me={me} />
              </Section>
            </Panel>
          ))}

          {!decisionFormat && panel('inputs', (
            <Panel className="p-5">
              <Section title={t('setup.section.inputs', { format: formatLabel(format) })} description={t(`setup.inputsHint.${format}`)}>
                <FormatConfigFields format={format} value={config} onChange={(p) => setConfig({ ...config, ...p })} people={people} objective={objective} />
                {format === 'status' && <p className="text-sm text-muted">{t('setup.statusAfter')}</p>}
              </Section>
            </Panel>
          ))}

          {panel('people', (
            <Panel className="p-5">
              <Section title={t('setup.section.people')} description={t('setup.section.peopleHint')}>
                <ul className="divide-y divide-border rounded-md border border-border">
                  <li className="flex min-h-11 items-center gap-3 px-3 py-2 text-base">
                    <Avatar name={nameOf(me)} size="sm" />
                    <span className="flex-1 font-medium text-fg">{nameOf(me)}</span>
                    <Badge dot={false}>{t('extensyv.owner')}</Badge>
                  </li>
                  {directory.filter((u) => u.id !== me).map((u) => (
                    <li key={u.id} className="flex flex-wrap items-center gap-3 px-3 py-2 text-base">
                      <Avatar name={u.name} size="sm" />
                      <span className="min-w-0 flex-1">
                        <span className="block font-medium text-fg">{u.name}</span>
                        {u.title && <span className="block text-sm text-muted">{u.title}</span>}
                      </span>
                      <Select className="w-40" value={invitees[u.id] ?? ''} data-testid={`invite-${u.id}`} aria-label={t('setup.invitationFor', { name: u.name })}
                        onChange={(e) => setInvitees({ ...invitees, [u.id]: e.target.value as Authority | '' })}>
                        <option value="">{t('setup.notInvited')}</option>
                        <option value="consulted">{t('authority.consulted')}</option>
                        <option value="decider">{t('authority.decider')}</option>
                        <option value="informed">{t('setup.informedOnly')}</option>
                      </Select>
                    </li>
                  ))}
                </ul>
                {(draft?.unmatched_attendees.length ?? 0) > 0 && (
                  <div className="mt-4 rounded-md border border-border p-3" data-testid="unmatched">
                    <p className="text-sm font-medium text-fg">{t('setup.unmatched')}</p>
                    <p className="mt-0.5 text-sm text-muted">{t('setup.unmatchedHint')}</p>
                    {draft!.unmatched_attendees.map((email) => (
                      <Checkbox key={email} label={email} checked={guestEmails.includes(email)} onChange={(e) => setGuestEmails(e.target.checked ? [...guestEmails, email] : guestEmails.filter((x) => x !== email))} />
                    ))}
                  </div>
                )}
              </Section>
            </Panel>
          ))}

          {decisionFormat && panel('decisions', (
            <Panel className="p-5">
              <Section title={t('setup.section.decisions')} description={t(format === 'governance' ? 'setup.section.decisionsHintGov' : 'setup.section.decisionsHint')}>
                <div className="space-y-5">
                  {decisions.map((d, i) => (
                    <DecisionForm key={i} value={d} index={i} people={people} governance={format === 'governance'}
                      onChange={(p) => setDecision(i, p)} onRemove={decisions.length > 1 ? () => setDecisions(decisions.filter((_, j) => j !== i)) : undefined} />
                  ))}
                  <Button onClick={() => setDecisions([...decisions, blankDecision(me, format === 'governance' ? 'majority' : 'single')])}>
                    <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('setup.addDecision')}
                  </Button>
                </div>
              </Section>
            </Panel>
          ))}

          {panel('options', <>
            <p className="text-sm text-muted">{t('setup.section.optionsHint')}</p>
            <AgentModelSection panel value={agentModel} onChange={setAgentModel} />
            {decisionFormat && (
              <Panel className="p-5">
                <Section title={t('setup.shadow.title')} description={t('setup.shadow.lead')}>
                  <Switch checked={shadow} onCheckedChange={setShadow} label={t('setup.shadow.label')} description={t('setup.shadow.description')} data-testid="shadow-switch" />
                </Section>
              </Panel>
            )}
            {!(decisionFormat && shadow) && (
              <Panel className="p-5">
                <Section title={t('setup.repeat.title')} description={t('setup.repeat.intro')}>
                  <RepeatControl start={new Date(start)} value={repeat} onChange={setRepeat} defaultLeadHours={leadHours} />
                </Section>
              </Panel>
            )}
          </>)}

          {panel('review', (
            <Panel className="p-5">
              <Section title={t('setup.section.review')} description={t('setup.section.reviewHint')}>
                <div className="space-y-4">
                  {participants.length === 1 && (
                    <Notice tone="info" data-testid="review-alone">
                      {t('setup.review.alone')} <Button size="sm" variant="ghost" onClick={() => go('people')}>{t('setup.review.invite')}</Button>
                    </Notice>
                  )}
                  <p className="text-sm text-muted">
                    {t('setup.review.next', { when: Number.isNaN(startDate.getTime()) ? '—' : startDate.toLocaleString(locale(), { dateStyle: 'medium', timeStyle: 'short' }) })}
                  </p>
                  <ErrorNote error={create.error} />
                  <div className="flex flex-wrap items-center gap-3">
                    <Button variant="primary" size="lg" disabled={!canCreate} loading={create.isPending} onClick={() => create.mutate()} data-testid="create">
                      {repeating ? t('setup.createRepeating') : t('setup.create')}
                    </Button>
                    <SaveTemplate draft={body} disabled={!ok.basics} />
                  </div>
                </div>
              </Section>
            </Panel>
          ))}

          <div className="flex items-center justify-between gap-3" data-testid="step-nav">
            {at > 0
              ? <Button variant="ghost" onClick={() => go(steps[at - 1])} data-testid="step-back"><ChevronLeft aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('setup.wizard.back')}</Button>
              : <span />}
            {!last && (
              <div className="flex min-w-0 items-center gap-3">
                {why && <span className="min-w-0 text-sm text-muted" data-testid="step-hint" role="status">{why}</span>}
                <Button variant="primary" disabled={valid[step] === false} onClick={() => go(steps[at + 1])} data-testid="step-next">
                  {t('setup.wizard.next')}<ChevronRight aria-hidden className="h-4 w-4" strokeWidth={1.75} />
                </Button>
              </div>
            )}
          </div>
        </form>

        <aside className={cn('min-w-0', step !== 'review' && 'max-lg:hidden')}>
          <div className="space-y-4 lg:sticky lg:top-0">
            <Panel>
              <PanelHeader title={t('setup.summary')} />
              <dl className="divide-y divide-border px-4 text-sm">
                {summary.map(([k, v]) => (
                  <div key={k} className="py-2.5"><dt className="text-xs text-muted">{k}</dt><dd className="mt-0.5 text-fg">{v}</dd></div>
                ))}
              </dl>
            </Panel>
          </div>
        </aside>
      </div>
    </div>
  )
}

import { useEffect, useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { ArrowUp, EyeOff, Lock, ShieldCheck, X } from 'lucide-react'
import { api, optional } from '../api/client'
import {
  Badge, Button, ButtonLink, ErrorNote, ErrorState, Field, IconButton, Input, Notice, PageHeader, Panel, PanelHeader, Section, Skeleton,
  SkeletonGroup, Textarea, useToast,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { RelTime } from '../components/ui'
import type { MandateInput, PreviousMandate, TrustSuggestion } from '../types'
import { useTranslation } from 'react-i18next'
import { dropSuggestion, useQueuedSuggestions } from '../lib/suggestions'
import { PrepWizard } from '../components/prep/PrepWizard'
import { AgentModelSection } from '../components/ai/AgentModelPicker'

/** A list of short strings the principal edits one per row. */
function ListEditor({ label, hint, items, onChange, placeholder, disabled, testid, noun }: {
  label: string; hint?: string; items: string[]; onChange: (v: string[]) => void; placeholder: string; disabled?: boolean; testid: string; noun: string
}) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState('')
  const id = useId()
  const add = () => { if (draft.trim()) { onChange([...items, draft.trim()]); setDraft('') } }
  return (
    <div role="group" aria-labelledby={`${id}-label`}>
      <div id={`${id}-label`} className="text-sm font-medium text-fg">{label}</div>
      {hint && <p className="mt-0.5 text-sm text-muted">{hint}</p>}
      {items.length > 0 && (
        <ol className="mt-2 divide-y divide-border rounded-md border border-border">
          {items.map((it, i) => (
            <li key={i} className="flex min-h-9 items-center gap-3 py-1 pr-1 pl-3 text-base">
              <span className="w-4 shrink-0 text-right text-sm text-faint tabular-nums">{i + 1}</span>
              <span className="min-w-0 flex-1 text-fg">{it}</span>
              {!disabled && (
                <span className="flex shrink-0">
                  <IconButton size="sm" disabled={i === 0} aria-label={t('mandate.moveUp', { item: it })} onClick={() => { const a = [...items]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; onChange(a) }}>
                    <ArrowUp aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                  </IconButton>
                  <IconButton size="sm" aria-label={t('mandate.removeItem', { item: it })} onClick={() => onChange(items.filter((_, j) => j !== i))}>
                    <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                  </IconButton>
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
      {items.length === 0 && disabled && <p className="mt-2 text-base text-muted">{t('mandate.none')}</p>}
      {!disabled && (
        <div className="mt-2 flex gap-2">
          <label htmlFor={`${id}-input`} className="sr-only">{t('mandate.addA', { noun })}</label>
          <Input id={`${id}-input`} data-testid={testid} value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } }} />
          <Button onClick={add} disabled={!draft.trim()} data-testid={`${testid}-add`}>{t('common.add')}</Button>
        </div>
      )}
    </div>
  )
}

/** While the Extensyv runs: add to the notes, add red lines, reorder priorities. The agent re-reads it on its next turn. */
function AmendPanel({ id, current, seed, onDone }: {
  id: string; current: { priorities: string[] }; seed?: { notes?: string; redLine?: string; priority?: string }; onDone: () => void
}) {
  const { t } = useTranslation()
  const toast = useToast()
  const [notes, setNotes] = useState(seed?.notes ?? '')
  const [redLines, setRedLines] = useState<string[]>(seed?.redLine ? [seed.redLine] : [])
  const [priorities, setPriorities] = useState<string[]>(seed?.priority ? [...current.priorities, seed.priority] : current.priorities)
  const changed = notes.trim() || redLines.length || JSON.stringify(priorities) !== JSON.stringify(current.priorities)
  const amend = useMutation({
    mutationFn: () => api.amendMandate(id, {
      ...(notes.trim() ? { notes_append: notes.trim() } : {}),
      ...(redLines.length ? { red_lines_add: redLines } : {}),
      ...(JSON.stringify(priorities) !== JSON.stringify(current.priorities) ? { priorities } : {}),
    }),
    onSuccess: () => { setNotes(''); setRedLines([]); toast(t('mandate.amended'), 'success'); onDone() },
  })
  return (
    <Panel data-testid="amend-mandate">
      <PanelHeader title={t('mandate.amendTitle')} />
      <div className="space-y-5 p-5">
        <Notice tone="info">{t('mandate.amendNote')}</Notice>
        <Field label={t('mandate.amendNotes')} hint={t('mandate.amendNotesHint')}>
          <Textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} data-testid="amend-notes" />
        </Field>
        <ListEditor label={t('mandate.amendRedLines')} hint={t('mandate.amendRedLinesHint')} items={redLines} onChange={setRedLines} placeholder={t('mandate.redLinePlaceholder')} testid="amend-redline" noun={t('mandate.redLineNoun')} />
        <ListEditor label={t('mandate.amendPriorities')} hint={t('mandate.amendPrioritiesHint')} items={priorities} onChange={setPriorities} placeholder={t('mandate.priorityPlaceholder')} testid="amend-priority" noun={t('mandate.priorityNoun')} />
        <ErrorNote error={amend.error} />
        <Button variant="primary" disabled={!changed} loading={amend.isPending} onClick={() => amend.mutate()} data-testid="amend-save">{t('mandate.amendSave')}</Button>
      </div>
    </Panel>
  )
}

/** The person's last mandate, offered as a starting point. Nothing is copied until they press the button, and the
 *  offer disappears as soon as this Extensyv has a mandate of its own. */
function PreviousMandateOffer({ id, onApply }: { id: string; onApply: (s: PreviousMandate) => void }) {
  const { t } = useTranslation()
  const [dismissed, setDismissed] = useState(false)
  const q = useQuery({ queryKey: ['mandate-previous', id], queryFn: () => api.previousMandate(id), ...optional })
  const s = q.data
  if (dismissed || !s?.available) return null
  const bits = [...(s.preferences?.priorities ?? []), ...(s.preferences?.red_lines ?? []), ...(s.rules ?? [])]
  return (
    <Panel data-testid="previous-mandate">
      <PanelHeader title={t('mandate.previous.title')} />
      <div className="space-y-3 px-4 py-3">
        <div>
          <p className="text-base text-fg">{t('mandate.previous.from', { title: s.extensyv_title })}</p>
          <p className="mt-0.5 text-sm text-muted">
            {t('mandate.previous.written')} <RelTime iso={s.locked_at} />
            {s.same_authority_level === false && <> · {t('mandate.previous.otherRole', { role: t(`authority.${s.authority_level}`) })}</>}
          </p>
        </div>
        {bits.length > 0 && (
          <ul className="flex flex-wrap gap-1.5">
            {bits.slice(0, 8).map((b, i) => (
              <li key={`${i}-${b}`} className="max-w-full truncate rounded-sm border border-border bg-subtle px-2 py-0.5 text-xs text-fg">{b}</li>
            ))}
            {bits.length > 8 && <li className="px-1 py-0.5 text-xs text-muted">{t('mandate.previous.more', { count: bits.length - 8 })}</li>}
          </ul>
        )}
        {s.preferences?.notes && (
          <p className="truncate text-sm text-muted" title={s.preferences.notes}>{t('mandate.previous.notes')} {s.preferences.notes}</p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" size="sm" onClick={() => { onApply(s); setDismissed(true) }} data-testid="use-previous-mandate">
            {t('mandate.previous.use')}
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setDismissed(true)} data-testid="dismiss-previous-mandate">
            {t('common.dismiss')}
          </Button>
        </div>
      </div>
    </Panel>
  )
}

/** Suggestions queued from Insights ("Apply to my next mandate"), offered on the next mandate form. */
function QueuedSuggestions({ onApply }: { onApply: (s: TrustSuggestion) => void }) {
  const { t } = useTranslation()
  const queued = useQueuedSuggestions()
  if (!queued.length) return null
  return (
    <Panel data-testid="queued-suggestions">
      <PanelHeader title={t('mandate.suggestionsTitle', { count: queued.length })} />
      <ul className="divide-y divide-border">
        {queued.map((s) => (
          <li key={`${s.kind}-${s.text}`} className="flex flex-wrap items-start gap-3 px-4 py-2.5">
            <Badge dot={false}>{t(`trust.kind.${s.kind}`, { defaultValue: s.kind })}</Badge>
            <span className="min-w-0 flex-1 text-base text-fg">{s.text}</span>
            <span className="flex gap-1">
              <Button size="sm" onClick={() => { onApply(s); dropSuggestion(s) }} data-testid="use-suggestion">{t('mandate.useSuggestion')}</Button>
              <IconButton size="sm" aria-label={t('common.dismiss')} onClick={() => dropSuggestion(s)}><X aria-hidden className="h-4 w-4" strokeWidth={1.5} /></IconButton>
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

export default function Mandate() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const toast = useToast()
  const extensyv = useQuery({ queryKey: ['extensyv', id], queryFn: () => api.extensyv(id) })
  const mine = useQuery({ queryKey: ['mandate', id], queryFn: () => api.myMandate(id) })
  const [priorities, setPriorities] = useState<string[]>([])
  const [redLines, setRedLines] = useState<string[]>([])
  const [rules, setRules] = useState<string[]>([])
  const [notes, setNotes] = useState('')
  const [threshold, setThreshold] = useState('')
  const [agentModel, setAgentModel] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [seed, setSeed] = useState<{ n: number; notes?: string; redLine?: string; priority?: string }>({ n: 0 })
  useBreadcrumbs([{ label: t('nav.extensyvs'), to: '/extensyvs' }, { label: extensyv.data?.title ?? t('extensyv.fallbackTitle'), to: `/extensyvs/${id}` }, { label: t('mandate.crumb') }])
  useEffect(() => {
    if (!mine.data || loaded) return
    setPriorities(mine.data.preferences?.priorities ?? [])
    setRedLines(mine.data.preferences?.red_lines ?? [])
    setRules(mine.data.rules ?? [])
    setNotes(mine.data.preferences?.notes ?? '')
    setThreshold(mine.data.escalation_thresholds?.stakes_above?.toString() ?? '')
    setAgentModel(mine.data.agent_model_id ?? null)
    setLoaded(true)
  }, [mine.data, loaded])
  const body = (): MandateInput => ({
    preferences: { priorities, red_lines: redLines, notes },
    rules,
    escalation_thresholds: threshold ? { stakes_above: Number(threshold) } : {},
    agent_model_id: agentModel,
  })
  const done = () => { qc.invalidateQueries({ queryKey: ['mandate', id] }); qc.invalidateQueries({ queryKey: ['extensyv', id] }); qc.invalidateQueries({ queryKey: ['extensyvs'] }) }
  const save = useMutation({ mutationFn: () => api.saveMandate(id, body()), onSuccess: () => { done(); toast(t('mandate.saved'), 'success') } })
  const lock = useMutation({
    mutationFn: async () => { await api.saveMandate(id, body()); return api.lockMandate(id) },
    onSuccess: () => { done(); toast(t('mandate.lockedToast'), 'success') },
  })
  if (mine.error) return <ErrorState error={mine.error} title={t('mandate.loadFailed')} onRetry={() => mine.refetch()} />
  if (!mine.data || !extensyv.data) {
    return (
      <SkeletonGroup className="space-y-3" label={t('mandate.loading')}>
        <Skeleton className="h-7 w-64" /><Skeleton className="h-4 w-96 max-w-full" /><Skeleton className="mt-6 h-72 w-full rounded-lg" />
      </SkeletonGroup>
    )
  }
  const locked = mine.data.locked
  const running = locked && extensyv.data.status === 'running'
  // the same test the card's basis uses: a mandate that says nothing is "empty", whatever else was filled in
  const empty = loaded && ![...priorities, ...redLines, ...rules].some((x) => x.trim()) && !notes.trim()
  const apply = (s: TrustSuggestion) => {
    if (running) {
      setSeed({ n: seed.n + 1, notes: s.kind === 'edit_notes' || s.kind === 'add_rule' ? s.text : undefined, redLine: s.kind === 'add_red_line' ? s.text : undefined, priority: s.kind === 'add_priority' ? s.text : undefined })
      return
    }
    if (s.kind === 'add_rule') setRules((x) => [...x, s.text])
    else if (s.kind === 'add_priority') setPriorities((x) => [...x, s.text])
    else if (s.kind === 'add_red_line') setRedLines((x) => [...x, s.text])
    else setNotes((x) => (x ? `${x}\n${s.text}` : s.text))
  }
  // Filling the form from the last mandate is not saving it: the person still reads it, edits it and locks.
  const applyPrevious = (s: PreviousMandate) => {
    setPriorities(s.preferences?.priorities ?? [])
    setRedLines(s.preferences?.red_lines ?? [])
    setNotes(s.preferences?.notes ?? '')
    setRules(s.rules ?? [])
    setThreshold(s.escalation_thresholds?.stakes_above?.toString() ?? '')
    if (s.agent_model_id) setAgentModel(s.agent_model_id)
    toast(t('mandate.previous.applied'), 'success')
  }
  const me = extensyv.data.participants.find((p) => p.user_id === mine.data.user_id)
  return (
    <div>
      <PageHeader
        title={t('mandate.title')}
        meta={
          <>
            <Badge tone={locked ? 'success' : 'warning'} icon={locked ? Lock : undefined}><span data-testid="mandate-state">{locked ? t('mandate.state.locked') : t('mandate.state.editable')}</span></Badge>
            <span>{extensyv.data.title}</span>
            <span aria-hidden className="text-faint">·</span>
            <span>{t(`authority.${mine.data.authority_level}`)}</span>
            {!locked && <><span aria-hidden className="text-faint">·</span><span>{t('mandate.locks')} <RelTime iso={extensyv.data.start_time} /></span></>}
          </>
        }
        actions={
          !locked ? (
            <>
              <Button onClick={() => save.mutate()} loading={save.isPending} data-testid="save-mandate">{t('mandate.saveDraft')}</Button>
              <Button variant="primary" onClick={() => lock.mutate()} loading={lock.isPending} data-testid="lock-mandate">
                {!lock.isPending && <Lock aria-hidden className="h-4 w-4" strokeWidth={1.5} />}{t('mandate.lock')}
              </Button>
            </>
          ) : <ButtonLink to={`/extensyvs/${id}`}>{t('mandate.back')}</ButtonLink>
        }
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_19rem]">
        <div className="min-w-0 space-y-4">
          {me && me.agent_state === 'frozen' && <Notice tone="warning">{t('mandate.frozen')}</Notice>}
          {(save.error || lock.error) && <Notice tone="danger" role="alert">{((save.error ?? lock.error) as Error).message}</Notice>}
          {!locked && extensyv.data.status === 'setup' && (
            <Notice tone={empty ? 'warning' : 'info'} data-testid="mandate-guide">
              <p className="font-medium">{empty ? t('mandate.guide.emptyTitle') : t('mandate.guide.title')}</p>
              <p className="mt-0.5 text-sm text-muted">{empty ? t('mandate.guide.emptyBody') : t('mandate.guide.body')}</p>
            </Notice>
          )}
          {!locked && extensyv.data.status === 'setup' && !mine.data.configured && <PreviousMandateOffer id={id} onApply={applyPrevious} />}
          {!locked && extensyv.data.status === 'setup' && <PrepWizard extensyvId={id} onConfirmed={() => { done(); setLoaded(false) }} />}
          {(!locked || running) && <QueuedSuggestions onApply={apply} />}
          {running && <AmendPanel key={seed.n} id={id} current={{ priorities: mine.data.preferences?.priorities ?? [] }} seed={seed} onDone={done} />}
          <Panel className="divide-y divide-border [&>section]:p-5">
            <Section title={t('mandate.priorities')} description={t('mandate.prioritiesHint')}>
              <ListEditor label={t('mandate.inOrder')} hint={t('mandate.inOrderHint')}
                items={priorities} onChange={setPriorities} placeholder={t('mandate.priorityPlaceholder')} disabled={locked} testid="priority" noun={t('mandate.priorityNoun')} />
            </Section>
            <Section title={t('mandate.redLines')} description={t('mandate.redLinesHint')}>
              <ListEditor label={t('mandate.never')} items={redLines} onChange={setRedLines} placeholder={t('mandate.redLineExample')} disabled={locked} testid="redline" noun={t('mandate.redLineNoun')} />
            </Section>
            <Section title={t('mandate.rules')} description={t('mandate.rulesHint')}>
              <ListEditor label={t('mandate.always')} items={rules} onChange={setRules} placeholder={t('mandate.ruleExample')} disabled={locked} testid="rule" noun={t('mandate.ruleNoun')} />
            </Section>
            <Section title={t('mandate.escalation')} description={t('mandate.escalationHint')}>
              <Field label={t('mandate.escalateAbove')} hint={t('mandate.escalateAboveHint')}>
                <Input type="number" min={0} inputMode="numeric" value={threshold} disabled={locked} data-testid="threshold" onChange={(e) => setThreshold(e.target.value)} placeholder="100000" className="max-w-[12rem] tabular-nums" />
              </Field>
            </Section>
            <AgentModelSection value={agentModel} onChange={setAgentModel} disabled={locked} />
            <Section title={t('mandate.notes')} description={t('mandate.notesHint')}>
              <Field label={t('mandate.notesLabel')}>
                <Textarea rows={4} value={notes} disabled={locked} onChange={(e) => setNotes(e.target.value)} placeholder={t('mandate.notesExample')} />
              </Field>
            </Section>
          </Panel>
        </div>
        <aside className="min-w-0 space-y-4">
          <Panel>
            <PanelHeader title={t('mandate.whoSees')} />
            <ul className="space-y-3 px-4 py-3 text-sm">
              <li className="flex gap-2.5"><EyeOff aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} /><span><span className="font-medium text-fg">{t('mandate.onlyYou')}</span> <span className="text-muted">{t('mandate.nobodyElse')}</span></span></li>
              <li className="flex gap-2.5"><ShieldCheck aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} /><span className="text-muted">{t('mandate.limits')}</span></li>
              <li className="flex gap-2.5"><Lock aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} /><span className="text-muted">{t('mandate.sealing')}</span></li>
            </ul>
          </Panel>
          {locked && <Notice tone="success" role="status">{t('mandate.ready')}</Notice>}
        </aside>
      </div>
    </div>
  )
}

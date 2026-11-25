import { useEffect, useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { ArrowUp, EyeOff, Lock, ShieldCheck, X } from 'lucide-react'
import { api } from '../api/client'
import {
  Badge, Button, ButtonLink, ErrorState, Field, IconButton, Input, Notice, PageHeader, Panel, PanelHeader, Section, Skeleton,
  SkeletonGroup, Textarea, useToast,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { RelTime } from '../components/ui'
import type { MandateInput } from '../types'

/** A list of short strings the principal edits one per row. */
function ListEditor({ label, hint, items, onChange, placeholder, disabled, testid, noun }: {
  label: string; hint?: string; items: string[]; onChange: (v: string[]) => void; placeholder: string; disabled?: boolean; testid: string; noun: string
}) {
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
                  <IconButton size="sm" disabled={i === 0} aria-label={`Move “${it}” up`} onClick={() => { const a = [...items]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; onChange(a) }}>
                    <ArrowUp aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                  </IconButton>
                  <IconButton size="sm" aria-label={`Remove “${it}”`} onClick={() => onChange(items.filter((_, j) => j !== i))}>
                    <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                  </IconButton>
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
      {items.length === 0 && disabled && <p className="mt-2 text-base text-muted">None.</p>}
      {!disabled && (
        <div className="mt-2 flex gap-2">
          <label htmlFor={`${id}-input`} className="sr-only">Add a {noun}</label>
          <Input id={`${id}-input`} data-testid={testid} value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } }} />
          <Button onClick={add} disabled={!draft.trim()} data-testid={`${testid}-add`}>Add</Button>
        </div>
      )}
    </div>
  )
}

export default function Mandate() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const toast = useToast()
  const meenoe = useQuery({ queryKey: ['meenoe', id], queryFn: () => api.meenoe(id) })
  const mine = useQuery({ queryKey: ['mandate', id], queryFn: () => api.myMandate(id) })
  const [priorities, setPriorities] = useState<string[]>([])
  const [redLines, setRedLines] = useState<string[]>([])
  const [rules, setRules] = useState<string[]>([])
  const [notes, setNotes] = useState('')
  const [threshold, setThreshold] = useState('')
  const [loaded, setLoaded] = useState(false)
  useBreadcrumbs([{ label: 'Meenoes', to: '/meenoes' }, { label: meenoe.data?.title ?? 'Meenoe', to: `/meenoes/${id}` }, { label: 'My mandate' }])
  useEffect(() => {
    if (!mine.data || loaded) return
    setPriorities(mine.data.preferences?.priorities ?? [])
    setRedLines(mine.data.preferences?.red_lines ?? [])
    setRules(mine.data.rules ?? [])
    setNotes(mine.data.preferences?.notes ?? '')
    setThreshold(mine.data.escalation_thresholds?.stakes_above?.toString() ?? '')
    setLoaded(true)
  }, [mine.data, loaded])
  const body = (): MandateInput => ({
    preferences: { priorities, red_lines: redLines, notes },
    rules,
    escalation_thresholds: threshold ? { stakes_above: Number(threshold) } : {},
  })
  const done = () => { qc.invalidateQueries({ queryKey: ['mandate', id] }); qc.invalidateQueries({ queryKey: ['meenoe', id] }); qc.invalidateQueries({ queryKey: ['meenoes'] }) }
  const save = useMutation({ mutationFn: () => api.saveMandate(id, body()), onSuccess: () => { done(); toast('Draft saved. You can change it until you lock it.', 'success') } })
  const lock = useMutation({
    mutationFn: async () => { await api.saveMandate(id, body()); return api.lockMandate(id) },
    onSuccess: () => { done(); toast('Mandate locked. Your agent is ready.', 'success') },
  })
  if (mine.error) return <ErrorState error={mine.error} title="Your mandate did not load" onRetry={() => mine.refetch()} />
  if (!mine.data || !meenoe.data) {
    return (
      <SkeletonGroup className="space-y-3" label="Loading your mandate">
        <Skeleton className="h-7 w-64" /><Skeleton className="h-4 w-96 max-w-full" /><Skeleton className="mt-6 h-72 w-full rounded-lg" />
      </SkeletonGroup>
    )
  }
  const locked = mine.data.locked
  const me = meenoe.data.participants.find((p) => p.user_id === mine.data.user_id)
  return (
    <div>
      <PageHeader
        title="Your agent's mandate"
        meta={
          <>
            <Badge tone={locked ? 'success' : 'warning'} icon={locked ? Lock : undefined}><span data-testid="mandate-state">{locked ? 'locked' : 'editable'}</span></Badge>
            <span>{meenoe.data.title}</span>
            <span aria-hidden className="text-faint">·</span>
            <span className="capitalize">{mine.data.authority_level}</span>
            {!locked && <><span aria-hidden className="text-faint">·</span><span>locks <RelTime iso={meenoe.data.start_time} /></span></>}
          </>
        }
        actions={
          !locked ? (
            <>
              <Button onClick={() => save.mutate()} loading={save.isPending} data-testid="save-mandate">Save draft</Button>
              <Button variant="primary" onClick={() => lock.mutate()} loading={lock.isPending} data-testid="lock-mandate">
                {!lock.isPending && <Lock aria-hidden className="h-4 w-4" strokeWidth={1.5} />}Lock mandate
              </Button>
            </>
          ) : <ButtonLink to={`/meenoes/${id}`}>Back to the Meenoe</ButtonLink>
        }
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_19rem]">
        <div className="min-w-0 space-y-4">
          {me && me.agent_state === 'frozen' && <Notice tone="warning">Your agent is frozen. It does not speak until it is unfrozen.</Notice>}
          {(save.error || lock.error) && <Notice tone="danger" role="alert">{((save.error ?? lock.error) as Error).message}</Notice>}
          <Panel className="divide-y divide-border [&>section]:p-5">
            <Section title="Priorities" description="What your agent optimizes for, most important first.">
              <ListEditor label="In order of importance" hint="For example: cost, optionality, speed, contract risk."
                items={priorities} onChange={setPriorities} placeholder="e.g. optionality" disabled={locked} testid="priority" noun="priority" />
            </Section>
            <Section title="Red lines" description="An option that crosses one blocks agreement.">
              <ListEditor label="Never agree to" items={redLines} onChange={setRedLines} placeholder="e.g. Never approve terms longer than 12 months" disabled={locked} testid="redline" noun="red line" />
            </Section>
            <Section title="Rules" description="Standing instructions your agent follows in every round.">
              <ListEditor label="Always" items={rules} onChange={setRules} placeholder="e.g. never approve >12 month terms" disabled={locked} testid="rule" noun="rule" />
            </Section>
            <Section title="Escalation" description="When your agent must come back to you instead of agreeing.">
              <Field label="Escalate above ($)" hint="Tell me if the leading option's value is above this.">
                <Input type="number" min={0} inputMode="numeric" value={threshold} disabled={locked} data-testid="threshold" onChange={(e) => setThreshold(e.target.value)} placeholder="100000" className="max-w-[12rem] tabular-nums" />
              </Field>
            </Section>
            <Section title="Notes" description="Context in your own words. Your agent reads it before every round.">
              <Field label="Notes for your agent">
                <Textarea rows={4} value={notes} disabled={locked} onChange={(e) => setNotes(e.target.value)} placeholder="I care about optionality." />
              </Field>
            </Section>
          </Panel>
        </div>
        <aside className="min-w-0 space-y-4">
          <Panel>
            <PanelHeader title="Who sees this" />
            <ul className="space-y-3 px-4 py-3 text-sm">
              <li className="flex gap-2.5"><EyeOff aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} /><span><span className="font-medium text-fg">Only you and your agent.</span> <span className="text-muted">Nobody else sees what you write here.</span></span></li>
              <li className="flex gap-2.5"><ShieldCheck aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} /><span className="text-muted">Your agent argues inside these limits and cannot exceed your authority or the Meenoe's constraints.</span></li>
              <li className="flex gap-2.5"><Lock aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} /><span className="text-muted">Locking seals it: it cannot change during the deliberation. At the start time, unlocked mandates lock as they are.</span></li>
            </ul>
          </Panel>
          {locked && <Notice tone="success" role="status">Locked. Your agent is ready.</Notice>}
        </aside>
      </div>
    </div>
  )
}

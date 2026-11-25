import { useEffect, useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { ArrowUp, Lock, X } from 'lucide-react'
import { api } from '../api/client'
import { BackLink, Badge, Button, ErrorNote, Field, IconButton, Input, Loading, Notice, PageHeader, Section, Textarea } from '../components/ui'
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
      <div id={`${id}-label`} className="text-caption font-semibold text-ink">{label}</div>
      {hint && <p className="mt-1 text-caption text-muted">{hint}</p>}
      {items.length > 0 && (
        <ol className="mt-2 divide-y divide-rule border-y border-rule">
          {items.map((it, i) => (
            <li key={i} className="flex min-h-11 items-center gap-4 py-1 text-body">
              <span className="w-6 shrink-0 text-right font-serif text-lead text-muted tabular-nums">{i + 1}</span>
              <span className="min-w-0 flex-1 text-ink">{it}</span>
              {!disabled && (
                <span className="flex shrink-0">
                  <IconButton disabled={i === 0} aria-label={`Move “${it}” up`} onClick={() => { const a = [...items]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; onChange(a) }}>
                    <ArrowUp aria-hidden className="h-4 w-4" strokeWidth={1.75} />
                  </IconButton>
                  <IconButton aria-label={`Remove “${it}”`} onClick={() => onChange(items.filter((_, j) => j !== i))}>
                    <X aria-hidden className="h-4 w-4" strokeWidth={1.75} />
                  </IconButton>
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
      {items.length === 0 && disabled && <p className="mt-2 text-body text-muted">None.</p>}
      {!disabled && (
        <div className="mt-2 flex gap-2">
          <label htmlFor={`${id}-input`} className="sr-only">Add a {noun}</label>
          <Input id={`${id}-input`} data-testid={testid} value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } }} />
          <Button onClick={add} data-testid={`${testid}-add`}>Add</Button>
        </div>
      )}
    </div>
  )
}

export default function Mandate() {
  const { id = '' } = useParams()
  const qc = useQueryClient()
  const meenoe = useQuery({ queryKey: ['meenoe', id], queryFn: () => api.meenoe(id) })
  const mine = useQuery({ queryKey: ['mandate', id], queryFn: () => api.myMandate(id) })
  const [priorities, setPriorities] = useState<string[]>([])
  const [redLines, setRedLines] = useState<string[]>([])
  const [rules, setRules] = useState<string[]>([])
  const [notes, setNotes] = useState('')
  const [threshold, setThreshold] = useState('')
  const [loaded, setLoaded] = useState(false)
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
  const save = useMutation({ mutationFn: () => api.saveMandate(id, body()), onSuccess: done })
  const lock = useMutation({
    mutationFn: async () => { await api.saveMandate(id, body()); return api.lockMandate(id) },
    onSuccess: done,
  })
  if (mine.error) return <ErrorNote error={mine.error} />
  if (!mine.data || !meenoe.data) return <Loading />
  const locked = mine.data.locked
  const me = meenoe.data.participants.find((p) => p.user_id === mine.data.user_id)
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        back={<BackLink to={`/meenoes/${id}`}>{meenoe.data.title}</BackLink>}
        eyebrow={
          <div className="flex flex-wrap items-center gap-4">
            <Badge tone={locked ? 'approve' : 'warn'} data-testid="mandate-state">{locked ? 'locked' : 'editable'}</Badge>
            <Badge tone="ink" dot={false}>{mine.data.authority_level}</Badge>
            <Badge tone="neutral" dot={false}>Private to you</Badge>
          </div>
        }
        title="Your agent's mandate"
        lead="Your agent argues for you inside these limits and cannot exceed your rights. Nobody else sees what you write here. The mandate locks at the start and cannot change during the deliberation."
      />
      {me && me.agent_state === 'frozen' && <Notice tone="warn" className="mb-8">Your agent is currently frozen. It does not speak until it is unfrozen.</Notice>}

      <div className="space-y-12">
        <Section title="Priorities" description="What your agent optimizes for, most important first.">
          <ListEditor label="In order of importance" hint="For example: cost, optionality, speed, contract risk."
            items={priorities} onChange={setPriorities} placeholder="e.g. optionality" disabled={locked} testid="priority" noun="priority" />
        </Section>
        <Section title="Limits" description="Where your agent must stop, and when it must come back to you.">
          <div className="space-y-8">
            <ListEditor label="Red lines" hint="An option that crosses one blocks agreement."
              items={redLines} onChange={setRedLines} placeholder="e.g. Never approve terms longer than 12 months" disabled={locked} testid="redline" noun="red line" />
            <ListEditor label="Rules" hint="Standing instructions your agent follows in every round."
              items={rules} onChange={setRules} placeholder="e.g. never approve >12 month terms" disabled={locked} testid="rule" noun="rule" />
            <Field label="Escalation threshold ($)" hint="Tell me if the leading option's value is above this.">
              <Input type="number" min={0} inputMode="numeric" value={threshold} disabled={locked} data-testid="threshold" onChange={(e) => setThreshold(e.target.value)} placeholder="100000" className="max-w-[16rem] tabular-nums" />
            </Field>
            <Field label="Notes for your agent" hint="Context in your own words. Your agent reads it before every round.">
              <Textarea value={notes} disabled={locked} onChange={(e) => setNotes(e.target.value)} placeholder="I care about optionality." />
            </Field>
          </div>
        </Section>
      </div>

      <div className="mt-12 border-t border-ink pt-6">
        <ErrorNote error={save.error ?? lock.error} />
        {!locked && (
          <div className="flex flex-wrap items-center justify-end gap-2">
            {save.isSuccess && <span role="status" className="mr-auto text-caption text-muted">Saved. You can still change it until you lock it.</span>}
            <Button onClick={() => save.mutate()} disabled={save.isPending} data-testid="save-mandate">{save.isSuccess ? 'Saved' : 'Save draft'}</Button>
            <Button variant="primary" onClick={() => lock.mutate()} disabled={lock.isPending} data-testid="lock-mandate">
              <Lock aria-hidden className="h-4 w-4" strokeWidth={1.75} />Lock mandate
            </Button>
          </div>
        )}
        {locked && <Notice tone="approve" role="status">Locked. Your agent is ready.</Notice>}
      </div>
    </div>
  )
}

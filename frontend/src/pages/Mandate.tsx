import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api/client'
import { Badge, Button, ErrorNote, Field, Input, Panel, Textarea } from '../components/ui'
import type { MandateInput } from '../types'

/** A list of short strings the principal edits one per row. */
function ListEditor({ label, hint, items, onChange, placeholder, disabled, testid }: {
  label: string; hint?: string; items: string[]; onChange: (v: string[]) => void; placeholder: string; disabled?: boolean; testid: string
}) {
  const [draft, setDraft] = useState('')
  const add = () => { if (draft.trim()) { onChange([...items, draft.trim()]); setDraft('') } }
  return (
    <Field label={label} hint={hint}>
      <ul className="mb-2 space-y-1.5">
        {items.map((it, i) => (
          <li key={i} className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-1.5 text-sm ring-1 ring-slate-200">
            <span className="w-5 text-xs text-slate-400">{i + 1}</span>
            <span className="flex-1">{it}</span>
            {!disabled && (
              <>
                <Button size="sm" variant="ghost" disabled={i === 0} aria-label="Move up" onClick={() => { const a = [...items]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; onChange(a) }}>↑</Button>
                <Button size="sm" variant="ghost" aria-label="Remove" onClick={() => onChange(items.filter((_, j) => j !== i))}>✕</Button>
              </>
            )}
          </li>
        ))}
      </ul>
      {!disabled && (
        <div className="flex gap-2">
          <Input data-testid={testid} value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add() } }} />
          <Button onClick={add} data-testid={`${testid}-add`}>Add</Button>
        </div>
      )}
    </Field>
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
  if (!mine.data || !meenoe.data) return <p className="text-sm text-slate-500">Loading…</p>
  const locked = mine.data.locked
  const me = meenoe.data.participants.find((p) => p.user_id === mine.data.user_id)

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <Link to={`/meenoes/${id}`} className="text-sm text-indigo-600 hover:underline">← {meenoe.data.title}</Link>
        <div className="mt-1 flex items-center gap-2">
          <h1 className="text-2xl font-semibold text-slate-900">My agent's mandate</h1>
          <Badge tone={locked ? 'green' : 'sky'} data-testid="mandate-state">{locked ? 'locked' : 'editable'}</Badge>
          <Badge tone="indigo">{mine.data.authority_level}</Badge>
        </div>
        <p className="mt-1 text-sm text-slate-500">
          Your agent argues for you inside these limits and cannot exceed your rights. Nobody else sees what you write here.
          The mandate locks at the start and cannot be changed during the deliberation.
          {me && me.agent_state === 'frozen' && ' Your agent is currently frozen.'}
        </p>
      </div>

      <Panel title="Priorities">
        <ListEditor label="In order of importance" hint="First is most important. e.g. cost, optionality, speed, contract risk."
          items={priorities} onChange={setPriorities} placeholder="e.g. optionality" disabled={locked} testid="priority" />
      </Panel>
      <Panel title="Limits">
        <div className="space-y-5">
          <ListEditor label="Red lines" hint="An option that crosses one blocks agreement."
            items={redLines} onChange={setRedLines} placeholder="e.g. Never approve terms longer than 12 months" disabled={locked} testid="redline" />
          <ListEditor label="Rules" items={rules} onChange={setRules} placeholder="e.g. never approve >12 month terms" disabled={locked} testid="rule" />
          <Field label="Escalation threshold ($)" hint="Tell me if the leading option's value is above this.">
            <Input type="number" min={0} value={threshold} disabled={locked} data-testid="threshold" onChange={(e) => setThreshold(e.target.value)} placeholder="100000" />
          </Field>
          <Field label="Notes for your agent"><Textarea value={notes} disabled={locked} onChange={(e) => setNotes(e.target.value)} placeholder="I care about optionality." /></Field>
        </div>
      </Panel>

      <ErrorNote error={save.error ?? lock.error} />
      {!locked && (
        <div className="flex justify-end gap-2">
          <Button onClick={() => save.mutate()} disabled={save.isPending} data-testid="save-mandate">{save.isSuccess ? 'Saved' : 'Save'}</Button>
          <Button variant="primary" onClick={() => lock.mutate()} disabled={lock.isPending} data-testid="lock-mandate">Lock mandate</Button>
        </div>
      )}
      {locked && <p className="text-right text-sm text-emerald-700">Locked. Your agent is ready.</p>}
    </div>
  )
}

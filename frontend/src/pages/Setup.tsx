import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api, useUserId } from '../api/client'
import { Badge, Button, ErrorNote, Field, Input, Panel, Select, Textarea, cn } from '../components/ui'
import { constraintLabel } from '../lib/format'
import type { Authority, Constraint, ConstraintKind, DecisionInput, Option } from '../types'

const STEPS = ['Basics', 'Constraints', 'People', 'Decisions', 'Review'] as const

function localInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

interface OptionRow { label: string; amount: string; term: string; detail: string }
interface DecisionRow { title: string; description: string; type: string; decider: string; options: OptionRow[] }
const blankOption = (): OptionRow => ({ label: '', amount: '', term: '', detail: '' })
const blankDecision = (decider: string): DecisionRow => ({
  title: '', description: '', type: 'approval', decider, options: [blankOption(), blankOption()],
})

export default function Setup() {
  const me = useUserId()!
  const nav = useNavigate()
  const qc = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const [step, setStep] = useState(0)

  const [title, setTitle] = useState('')
  const [objective, setObjective] = useState('')
  const [agenda, setAgenda] = useState('')
  const [start, setStart] = useState(() => localInput(new Date(Date.now() + 30 * 60_000)))
  const [duration, setDuration] = useState(30)
  const [constraints, setConstraints] = useState<Constraint[]>([])
  const [invitees, setInvitees] = useState<Record<string, Authority | ''>>({})
  const [decisions, setDecisions] = useState<DecisionRow[]>([blankDecision(me)])

  // constraint draft
  const [ckind, setCkind] = useState<ConstraintKind>('approval_above')
  const [cval, setCval] = useState('')
  const [capprover, setCapprover] = useState('')
  const [crole, setCrole] = useState('legal')

  const participants = useMemo(
    () => [me, ...Object.entries(invitees).filter(([, v]) => v).map(([k]) => k)],
    [me, invitees],
  )
  const nameOf = (id: string) => users.data?.find((u) => u.id === id)?.name ?? id

  const addConstraint = () => {
    const n = Number(cval)
    let c: Constraint | null = null
    if (ckind === 'max_amount' && n > 0) c = { kind: ckind, label: '', params: { max: n } }
    if (ckind === 'max_term_months' && n > 0) c = { kind: ckind, label: '', params: { max: n } }
    if (ckind === 'approval_above' && n >= 0 && cval !== '') {
      c = { kind: ckind, label: '', params: { amount: n, approver_id: capprover || me } }
    }
    if (ckind === 'required_signoff' && crole.trim()) c = { kind: ckind, label: '', params: { role: crole.trim() } }
    if (!c) return
    c.label = constraintLabel(c).replace(/without (\S+)$/, (_, who) => `without ${nameOf(who)}`)
    setConstraints([...constraints, c])
    setCval('')
  }

  const create = useMutation({
    mutationFn: () => {
      const decs: DecisionInput[] = decisions
        .filter((d) => d.title.trim())
        .map((d) => ({
          title: d.title.trim(), description: d.description.trim(), decision_type: d.type, decider_id: d.decider,
          options: d.options.filter((o) => o.label.trim()).map((o, i): Partial<Option> => ({
            id: `opt-${i + 1}`, label: o.label.trim(), detail: o.detail.trim(),
            ...(o.amount ? { amount: Number(o.amount) } : {}), ...(o.term ? { term_months: Number(o.term) } : {}),
          })),
        }))
      return api.createMeenoe({
        title: title.trim(), objective: objective.trim(), agenda: agenda.split('\n').map((s) => s.trim()).filter(Boolean),
        constraints, start_time: new Date(start).toISOString(), duration_minutes: duration,
        invitees: Object.entries(invitees).filter(([, v]) => v).map(([user_id, v]) => ({ user_id, authority_level: v as Authority })),
        decisions: decs,
      })
    },
    onSuccess: (m) => {
      qc.invalidateQueries({ queryKey: ['meenoes'] })
      nav(`/meenoes/${m.id}`)
    },
  })

  const setDecision = (i: number, patch: Partial<DecisionRow>) =>
    setDecisions(decisions.map((d, j) => (j === i ? { ...d, ...patch } : d)))
  const setOption = (i: number, k: number, patch: Partial<OptionRow>) =>
    setDecision(i, { options: decisions[i].options.map((o, j) => (j === k ? { ...o, ...patch } : o)) })

  const valid = [
    title.trim().length > 0 && !!start,
    true,
    true,
    decisions.some((d) => d.title.trim() && d.options.filter((o) => o.label.trim()).length >= 1),
    true,
  ]

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">New Meenoe</h1>
        <p className="text-sm text-slate-500">Set it up like a meeting. Invitees configure their agents before it starts.</p>
      </div>

      <ol className="flex gap-1 text-sm" aria-label="Steps">
        {STEPS.map((s, i) => (
          <li key={s} className="flex-1">
            <button
              type="button" onClick={() => setStep(i)} data-testid={`step-${s.toLowerCase()}`}
              className={cn('w-full rounded-lg px-2 py-2 text-center font-medium',
                i === step ? 'bg-indigo-600 text-white' : i < step ? 'bg-indigo-50 text-indigo-700' : 'bg-white text-slate-500 ring-1 ring-slate-200')}
            >
              {i + 1}. {s}
            </button>
          </li>
        ))}
      </ol>

      {step === 0 && (
        <Panel title="Basics">
          <div className="space-y-4">
            <Field label="Title"><Input data-testid="title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Q4 Vendor Consolidation" /></Field>
            <Field label="Objective"><Textarea value={objective} onChange={(e) => setObjective(e.target.value)} placeholder="Decide which vendors to consolidate" /></Field>
            <Field label="Agenda" hint="One item per line."><Textarea value={agenda} onChange={(e) => setAgenda(e.target.value)} /></Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Start time" hint="Mandates lock automatically at this time."><Input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
              <Field label="Duration (minutes)"><Input type="number" min={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} /></Field>
            </div>
          </div>
        </Panel>
      )}

      {step === 1 && (
        <Panel title="Constraints">
          <p className="mb-3 text-sm text-slate-500">Rules every agent must obey. The runtime enforces them: they are checked in code, not in a prompt.</p>
          <ul className="mb-4 space-y-2">
            {constraints.map((c, i) => (
              <li key={i} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-sm ring-1 ring-slate-200">
                <span>{c.label}</span>
                <Button size="sm" variant="ghost" onClick={() => setConstraints(constraints.filter((_, j) => j !== i))}>Remove</Button>
              </li>
            ))}
            {constraints.length === 0 && <li className="text-sm text-slate-400">No constraints yet.</li>}
          </ul>
          <div className="grid gap-3 sm:grid-cols-[1.4fr_1fr_1fr_auto] sm:items-end">
            <Field label="Rule">
              <Select value={ckind} onChange={(e) => setCkind(e.target.value as ConstraintKind)} data-testid="constraint-kind">
                <option value="approval_above">Commitments above an amount need a specific approver</option>
                <option value="required_signoff">Requires a role's sign-off</option>
                <option value="max_amount">Hard cap on amount</option>
                <option value="max_term_months">Hard cap on term (months)</option>
              </Select>
            </Field>
            {ckind === 'required_signoff' ? (
              <Field label="Role"><Input value={crole} onChange={(e) => setCrole(e.target.value)} /></Field>
            ) : (
              <Field label={ckind === 'max_term_months' ? 'Months' : 'Amount ($)'}>
                <Input type="number" min={0} value={cval} onChange={(e) => setCval(e.target.value)} data-testid="constraint-value" />
              </Field>
            )}
            {ckind === 'approval_above' ? (
              <Field label="Approver">
                <Select value={capprover || me} onChange={(e) => setCapprover(e.target.value)}>
                  {users.data?.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                </Select>
              </Field>
            ) : <div />}
            <Button onClick={addConstraint} data-testid="add-constraint">Add</Button>
          </div>
        </Panel>
      )}

      {step === 2 && (
        <Panel title="People">
          <p className="mb-3 text-sm text-slate-500">You are the owner. Each invitee gets an advocate agent and sets its mandate before the start.</p>
          <ul className="divide-y divide-slate-100">
            <li className="flex items-center justify-between py-2 text-sm"><span>{nameOf(me)} <Badge tone="indigo">owner</Badge></span></li>
            {users.data?.filter((u) => u.id !== me).map((u) => (
              <li key={u.id} className="flex items-center justify-between py-2 text-sm">
                <span>{u.name} <span className="text-slate-400">{u.title}</span></span>
                <Select className="!w-40 !py-1" value={invitees[u.id] ?? ''} data-testid={`invite-${u.id}`}
                  onChange={(e) => setInvitees({ ...invitees, [u.id]: e.target.value as Authority | '' })}>
                  <option value="">Not invited</option>
                  <option value="consulted">Consulted</option>
                  <option value="decider">Decider</option>
                  <option value="informed">Informed only</option>
                </Select>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      {step === 3 && (
        <div className="space-y-4">
          {decisions.map((d, i) => (
            <Panel key={i} title={`Decision ${i + 1}`} action={decisions.length > 1 && (
              <Button size="sm" variant="ghost" onClick={() => setDecisions(decisions.filter((_, j) => j !== i))}>Remove</Button>)}>
              <div className="space-y-3">
                <Field label="Title"><Input data-testid={`d${i}-title`} value={d.title} onChange={(e) => setDecision(i, { title: e.target.value })} placeholder="Acme renewal" /></Field>
                <Field label="Description"><Textarea value={d.description} onChange={(e) => setDecision(i, { description: e.target.value })} /></Field>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Type">
                    <Select value={d.type} onChange={(e) => setDecision(i, { type: e.target.value })}>
                      {['approval', 'vote', 'prioritization', 'resource', 'other'].map((t) => <option key={t}>{t}</option>)}
                    </Select>
                  </Field>
                  <Field label="Decider" hint="The only person who can close it.">
                    <Select value={d.decider} onChange={(e) => setDecision(i, { decider: e.target.value })}>
                      {participants.map((id) => <option key={id} value={id}>{nameOf(id)}</option>)}
                    </Select>
                  </Field>
                </div>
                <div className="space-y-2">
                  <div className="text-xs font-medium text-slate-600">Options</div>
                  {d.options.map((o, k) => (
                    <div key={k} className="grid gap-2 sm:grid-cols-[2fr_1fr_1fr_auto]">
                      <Input placeholder="Label" data-testid={`d${i}-o${k}-label`} value={o.label} onChange={(e) => setOption(i, k, { label: e.target.value })} />
                      <Input placeholder="$ / year" type="number" value={o.amount} onChange={(e) => setOption(i, k, { amount: e.target.value })} />
                      <Input placeholder="Term (months)" type="number" value={o.term} onChange={(e) => setOption(i, k, { term: e.target.value })} />
                      <Button size="sm" variant="ghost" disabled={d.options.length <= 1}
                        onClick={() => setDecision(i, { options: d.options.filter((_, j) => j !== k) })}>✕</Button>
                    </div>
                  ))}
                  <Button size="sm" onClick={() => setDecision(i, { options: [...d.options, blankOption()] })}>Add option</Button>
                </div>
              </div>
            </Panel>
          ))}
          <Button onClick={() => setDecisions([...decisions, blankDecision(me)])}>Add another decision</Button>
        </div>
      )}

      {step === 4 && (
        <Panel title="Review">
          <dl className="space-y-3 text-sm">
            <div><dt className="text-xs text-slate-500">Title</dt><dd className="font-medium">{title || '—'}</dd></div>
            <div><dt className="text-xs text-slate-500">Starts</dt><dd>{new Date(start).toLocaleString()} · {duration} min</dd></div>
            <div><dt className="text-xs text-slate-500">Participants</dt><dd>{participants.map(nameOf).join(', ')}</dd></div>
            <div><dt className="text-xs text-slate-500">Constraints</dt><dd>{constraints.length ? constraints.map((c) => c.label).join(' · ') : 'None'}</dd></div>
            <div><dt className="text-xs text-slate-500">Decisions</dt><dd>{decisions.filter((d) => d.title.trim()).map((d) => d.title).join(' · ') || 'None'}</dd></div>
          </dl>
        </Panel>
      )}

      <ErrorNote error={create.error} />
      <div className="flex justify-between">
        <Button disabled={step === 0} onClick={() => setStep(step - 1)}>Back</Button>
        {step < STEPS.length - 1 ? (
          <Button variant="primary" disabled={!valid[step]} onClick={() => setStep(step + 1)} data-testid="next">Next</Button>
        ) : (
          <Button variant="primary" disabled={!valid[0] || !valid[3] || create.isPending} onClick={() => create.mutate()} data-testid="create">
            Create Meenoe
          </Button>
        )}
      </div>
    </div>
  )
}

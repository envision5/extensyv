import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api, useMyId } from '../api/client'
import { Check, Plus, Scale, X } from 'lucide-react'
import { Avatar, BackLink, Badge, Button, ErrorNote, Field, IconButton, Input, PageHeader, Section, Select, Textarea, cn } from '../components/ui'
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
  const me = useMyId()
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

  const goNext = () => setStep(step + 1)
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader
        back={<BackLink to="/">All Meenoes</BackLink>}
        title="New Meenoe"
        lead="Set it up like a meeting. Invitees write their agents' mandates before it starts."
      />
      <nav aria-label="Steps" className="-mx-4 mb-8 overflow-x-auto px-4">
        <ol className="flex min-w-max gap-6 border-b border-rule sm:min-w-0 sm:justify-between">
          {STEPS.map((s, i) => (
            <li key={s}>
              <button
                type="button" onClick={() => setStep(i)} data-testid={`step-${s.toLowerCase()}`}
                aria-current={i === step ? 'step' : undefined}
                className={cn('-mb-px inline-flex min-h-11 items-center gap-2 border-b-2 text-body transition-colors',
                  i === step ? 'border-accent font-semibold text-ink' : 'border-transparent text-muted hover:text-ink')}
              >
                <span className={cn('font-mono text-micro', i < step ? 'text-approve' : '')}>{i < step ? <Check aria-hidden className="h-4 w-4" strokeWidth={2} /> : i + 1}</span>
                {s}
              </button>
            </li>
          ))}
        </ol>
      </nav>

      {step === 0 && (
        <Section title="Basics" description="What the meeting would have been called, and what it must decide.">
          <div className="space-y-6">
            <Field label="Title"><Input data-testid="title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Q4 Vendor Consolidation" /></Field>
            <Field label="Objective" hint="One sentence. Agents read it as the purpose of the deliberation."><Textarea value={objective} onChange={(e) => setObjective(e.target.value)} placeholder="Decide which vendors to consolidate" /></Field>
            <Field label="Agenda" hint="One item per line."><Textarea value={agenda} onChange={(e) => setAgenda(e.target.value)} /></Field>
            <div className="grid gap-6 sm:grid-cols-2">
              <Field label="Start time" hint="Mandates lock automatically at this time."><Input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
              <Field label="Duration (minutes)"><Input type="number" min={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} className="tabular-nums" /></Field>
            </div>
          </div>
        </Section>
      )}
      {step === 1 && (
        <Section title="Constraints" description="Rules every agent must obey. The runtime enforces them: they are checked in code, not in a prompt.">
          <ul className="mb-6 divide-y divide-rule border-y border-rule">
            {constraints.map((c, i) => (
              <li key={i} className="flex min-h-11 items-center justify-between gap-4 py-1 text-body">
                <span className="flex items-center gap-2"><Scale aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.75} />{c.label}</span>
                <Button size="sm" variant="quiet" onClick={() => setConstraints(constraints.filter((_, j) => j !== i))}>Remove</Button>
              </li>
            ))}
            {constraints.length === 0 && <li className="py-2 text-body text-muted">No constraints yet.</li>}
          </ul>
          <div className="grid gap-4 sm:grid-cols-[1.4fr_1fr_1fr_auto] sm:items-end">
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
                <Input type="number" min={0} value={cval} onChange={(e) => setCval(e.target.value)} data-testid="constraint-value" className="tabular-nums" />
              </Field>
            )}
            {ckind === 'approval_above' ? (
              <Field label="Approver">
                <Select value={capprover || me} onChange={(e) => setCapprover(e.target.value)}>
                  {users.data?.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                </Select>
              </Field>
            ) : <div />}
            <Button onClick={addConstraint} data-testid="add-constraint"><Plus aria-hidden className="h-4 w-4" strokeWidth={2} />Add</Button>
          </div>
        </Section>
      )}
      {step === 2 && (
        <Section title="People" description="You are the owner. Each invitee gets an advocate agent and sets its mandate before the start.">
          <ul className="divide-y divide-rule border-y border-rule">
            <li className="flex min-h-12 items-center gap-4 py-2 text-body">
              <Avatar name={nameOf(me)} />
              <span className="flex-1 font-medium text-ink">{nameOf(me)}</span>
              <Badge tone="ink">owner</Badge>
            </li>
            {users.data?.filter((u) => u.id !== me).map((u) => (
              <li key={u.id} className="flex flex-wrap items-center gap-4 py-2 text-body">
                <Avatar name={u.name} />
                <span className="min-w-0 flex-1">
                  <span className="block font-medium text-ink">{u.name}</span>
                  {u.title && <span className="block text-caption text-muted">{u.title}</span>}
                </span>
                <Select className="!w-44" value={invitees[u.id] ?? ''} data-testid={`invite-${u.id}`} aria-label={`Invitation for ${u.name}`}
                  onChange={(e) => setInvitees({ ...invitees, [u.id]: e.target.value as Authority | '' })}>
                  <option value="">Not invited</option>
                  <option value="consulted">Consulted</option>
                  <option value="decider">Decider</option>
                  <option value="informed">Informed only</option>
                </Select>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {step === 3 && (
        <div className="space-y-12">
          {decisions.map((d, i) => (
            <Section key={i} title={`Decision ${i + 1}`} action={decisions.length > 1 && (
              <Button size="sm" variant="quiet" onClick={() => setDecisions(decisions.filter((_, j) => j !== i))}>Remove decision</Button>)}>
              <div className="space-y-6">
                <Field label="Title"><Input data-testid={`d${i}-title`} value={d.title} onChange={(e) => setDecision(i, { title: e.target.value })} placeholder="Acme renewal" /></Field>
                <Field label="Description" hint="The question, in the words you would use in the meeting invite."><Textarea value={d.description} onChange={(e) => setDecision(i, { description: e.target.value })} /></Field>
                <div className="grid gap-6 sm:grid-cols-2">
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
                <fieldset>
                  <legend className="text-caption font-semibold text-ink">Options</legend>
                  <p className="mt-1 text-caption text-muted">At least one. Amount per year and term in months are optional but let the runtime check constraints.</p>
                  <div className="mt-2 hidden grid-cols-[2fr_1fr_1fr_2.75rem] gap-2 sm:grid" aria-hidden>
                    <span className="text-micro font-semibold uppercase tracking-[0.06em] text-muted">Label</span>
                    <span className="text-micro font-semibold uppercase tracking-[0.06em] text-muted">$ / year</span>
                    <span className="text-micro font-semibold uppercase tracking-[0.06em] text-muted">Term (mo)</span>
                    <span />
                  </div>
                  <div className="mt-2 space-y-2">
                    {d.options.map((o, k) => (
                      <div key={k} className="grid grid-cols-[1fr_1fr_2.75rem] gap-2 sm:grid-cols-[2fr_1fr_1fr_2.75rem]">
                        <Input placeholder="Label" aria-label={`Option ${k + 1} label`} className="col-span-3 sm:col-span-1" data-testid={`d${i}-o${k}-label`} value={o.label} onChange={(e) => setOption(i, k, { label: e.target.value })} />
                        <Input placeholder="$ / year" aria-label={`Option ${k + 1} amount per year`} type="number" className="tabular-nums" value={o.amount} onChange={(e) => setOption(i, k, { amount: e.target.value })} />
                        <Input placeholder="Months" aria-label={`Option ${k + 1} term in months`} type="number" className="tabular-nums" value={o.term} onChange={(e) => setOption(i, k, { term: e.target.value })} />
                        <IconButton aria-label={`Remove option ${k + 1}`} disabled={d.options.length <= 1}
                          onClick={() => setDecision(i, { options: d.options.filter((_, j) => j !== k) })}>
                          <X aria-hidden className="h-4 w-4" strokeWidth={1.75} />
                        </IconButton>
                      </div>
                    ))}
                  </div>
                  <Button size="sm" variant="quiet" className="mt-2" onClick={() => setDecision(i, { options: [...d.options, blankOption()] })}>
                    <Plus aria-hidden className="h-4 w-4" strokeWidth={2} />Add option
                  </Button>
                </fieldset>
              </div>
            </Section>
          ))}
          <Button onClick={() => setDecisions([...decisions, blankDecision(me)])}><Plus aria-hidden className="h-4 w-4" strokeWidth={2} />Add another decision</Button>
        </div>
      )}
      {step === 4 && (
        <Section title="Review" description="Check that it reads right before you create it.">
          <dl className="divide-y divide-rule border-y border-rule">
            {[
              ['Title', title || '—'],
              ['Starts', `${new Date(start).toLocaleString()} · ${duration} min`],
              ['Participants', participants.map(nameOf).join(', ')],
              ['Constraints', constraints.length ? constraints.map((c) => c.label).join(' · ') : 'None'],
              ['Decisions', decisions.filter((d) => d.title.trim()).map((d) => d.title).join(' · ') || 'None'],
            ].map(([k, v]) => (
              <div key={k} className="grid gap-x-6 gap-y-1 py-2 sm:grid-cols-[8rem_minmax(0,1fr)]">
                <dt className="text-micro font-semibold uppercase tracking-[0.06em] text-muted sm:pt-1">{k}</dt>
                <dd className="text-body text-ink">{v}</dd>
              </div>
            ))}
          </dl>
        </Section>
      )}
      <div className="mt-8"><ErrorNote error={create.error} /></div>
      <div className="mt-8 flex justify-between border-t border-ink pt-6">
        <Button variant="quiet" disabled={step === 0} onClick={() => setStep(step - 1)}>Back</Button>
        {step < STEPS.length - 1 ? (
          <Button variant="primary" disabled={!valid[step]} onClick={goNext} data-testid="next">Next: {STEPS[step + 1]}</Button>
        ) : (
          <Button variant="primary" disabled={!valid[0] || !valid[3] || create.isPending} onClick={() => create.mutate()} data-testid="create">
            Create Meenoe
          </Button>
        )}
      </div>
    </div>
  )
}

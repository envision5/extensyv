import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { Check, Circle, Plus, Scale, Trash2, X } from 'lucide-react'
import { api, useMyId } from '../api/client'
import {
  Avatar, Badge, Button, ButtonLink, ErrorNote, Field, IconButton, Input, PageHeader, Panel, PanelHeader, Section, Select,
  Textarea, cn,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { constraintLabel, plural } from '../lib/format'
import type { Authority, Constraint, ConstraintKind, DecisionInput, Option } from '../types'

const SECTIONS = ['Basics', 'Constraints', 'People', 'Decisions'] as const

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

/** A focused form page: the Meenoe on the left, section by section; a live summary and the create button on the right. */
export default function Setup() {
  const me = useMyId()
  const nav = useNavigate()
  const qc = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  useBreadcrumbs([{ label: 'Meenoes', to: '/meenoes' }, { label: 'New Meenoe' }])

  const [title, setTitle] = useState('')
  const [objective, setObjective] = useState('')
  const [agenda, setAgenda] = useState('')
  const [start, setStart] = useState(() => localInput(new Date(Date.now() + 30 * 60_000)))
  const [duration, setDuration] = useState(30)
  const [constraints, setConstraints] = useState<Constraint[]>([])
  const [invitees, setInvitees] = useState<Record<string, Authority | ''>>({})
  const [decisions, setDecisions] = useState<DecisionRow[]>([blankDecision(me)])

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

  const readyDecisions = decisions.filter((d) => d.title.trim() && d.options.some((o) => o.label.trim()))
  const ok = { Basics: title.trim().length > 0 && !!start, Constraints: true, People: participants.length > 1, Decisions: readyDecisions.length > 0 }
  const canCreate = ok.Basics && ok.Decisions
  const startDate = new Date(start)

  return (
    <div>
      <PageHeader
        title="New Meenoe"
        meta={<span>Set it up like a meeting. Invitees write their agents' mandates before it starts.</span>}
        actions={<ButtonLink to="/meenoes" variant="ghost">Cancel</ButtonLink>}
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <form className="min-w-0 space-y-4" onSubmit={(e) => e.preventDefault()}>
          <Panel id="basics" className="scroll-mt-4 p-5">
            <Section title="Basics" description="What the meeting would have been called, and what it must decide.">
              <div className="space-y-4">
                <Field label="Title"><Input data-testid="title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Q4 Vendor Consolidation" required /></Field>
                <Field label="Objective" hint="One sentence. Agents read it as the purpose of the deliberation."><Textarea rows={2} value={objective} onChange={(e) => setObjective(e.target.value)} placeholder="Decide which vendors to consolidate" /></Field>
                <Field label="Agenda" hint="One item per line." optional><Textarea value={agenda} onChange={(e) => setAgenda(e.target.value)} /></Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Start time" hint="Mandates lock automatically at this time."><Input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
                  <Field label="Duration (minutes)"><Input type="number" min={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} className="tabular-nums" /></Field>
                </div>
              </div>
            </Section>
          </Panel>

          <Panel id="constraints" className="scroll-mt-4 p-5">
            <Section title="Constraints" description="Rules every agent must obey. They are checked in code, not in a prompt.">
              {constraints.length > 0 && (
                <ul className="mb-4 divide-y divide-border rounded-md border border-border">
                  {constraints.map((c, i) => (
                    <li key={i} className="flex min-h-9 items-center justify-between gap-3 py-1 pr-1 pl-3 text-base">
                      <span className="flex items-center gap-2"><Scale aria-hidden className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />{c.label}</span>
                      <IconButton size="sm" aria-label={`Remove “${c.label}”`} onClick={() => setConstraints(constraints.filter((_, j) => j !== i))}>
                        <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                      </IconButton>
                    </li>
                  ))}
                </ul>
              )}
              <div className="grid gap-3 sm:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
                <Field label="Rule">
                  <Select value={ckind} onChange={(e) => setCkind(e.target.value as ConstraintKind)} data-testid="constraint-kind">
                    <option value="approval_above">Approval needed above an amount</option>
                    <option value="required_signoff">A role must sign off</option>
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
                ) : <div className="max-sm:hidden" />}
                <Button onClick={addConstraint} data-testid="add-constraint"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />Add</Button>
              </div>
            </Section>
          </Panel>

          <Panel id="people" className="scroll-mt-4 p-5">
            <Section title="People" description="You are the owner. Each invitee gets an advocate agent and writes its mandate before the start.">
              <ul className="divide-y divide-border rounded-md border border-border">
                <li className="flex min-h-11 items-center gap-3 px-3 py-2 text-base">
                  <Avatar name={nameOf(me)} size="sm" />
                  <span className="flex-1 font-medium text-fg">{nameOf(me)}</span>
                  <Badge dot={false}>Owner</Badge>
                </li>
                {users.data?.filter((u) => u.id !== me).map((u) => (
                  <li key={u.id} className="flex flex-wrap items-center gap-3 px-3 py-2 text-base">
                    <Avatar name={u.name} size="sm" />
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium text-fg">{u.name}</span>
                      {u.title && <span className="block text-sm text-muted">{u.title}</span>}
                    </span>
                    <Select className="w-40" value={invitees[u.id] ?? ''} data-testid={`invite-${u.id}`} aria-label={`Invitation for ${u.name}`}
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
          </Panel>

          <Panel id="decisions" className="scroll-mt-4 p-5">
            <Section title="Decisions" description="What the Meenoe must decide. Each decision gets its own deliberation and its own card.">
              <div className="space-y-5">
                {decisions.map((d, i) => (
                  <fieldset key={i} className="space-y-4 rounded-md border border-border p-4">
                    <legend className="-ml-1 px-1 text-sm font-medium text-fg">Decision {i + 1}</legend>
                    {decisions.length > 1 && (
                      <div className="-mt-2 flex justify-end">
                        <Button size="sm" variant="ghost" onClick={() => setDecisions(decisions.filter((_, j) => j !== i))}>
                          <Trash2 aria-hidden className="h-4 w-4" strokeWidth={1.5} />Remove
                        </Button>
                      </div>
                    )}
                    <Field label="Title"><Input data-testid={`d${i}-title`} value={d.title} onChange={(e) => setDecision(i, { title: e.target.value })} placeholder="Acme renewal" /></Field>
                    <Field label="Description" hint="The question, in the words you would use in the meeting invite."><Textarea rows={2} value={d.description} onChange={(e) => setDecision(i, { description: e.target.value })} /></Field>
                    <div className="grid gap-4 sm:grid-cols-2">
                      <Field label="Type">
                        <Select value={d.type} onChange={(e) => setDecision(i, { type: e.target.value })}>
                          {['approval', 'vote', 'prioritization', 'resource', 'other'].map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
                        </Select>
                      </Field>
                      <Field label="Decider" hint="The only person who can close it.">
                        <Select value={d.decider} onChange={(e) => setDecision(i, { decider: e.target.value })}>
                          {participants.map((id) => <option key={id} value={id}>{nameOf(id)}</option>)}
                        </Select>
                      </Field>
                    </div>
                    <div>
                      <div className="text-sm font-medium text-fg">Options</div>
                      <p className="mt-0.5 text-sm text-muted">At least one. Amount per year and term let the runtime check the constraints.</p>
                      <div className="mt-2 hidden grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)_2rem] gap-2 text-xs text-muted sm:grid" aria-hidden>
                        <span>Label</span><span className="text-right">$ / year</span><span className="text-right">Term (months)</span><span />
                      </div>
                      <div className="mt-1.5 space-y-2">
                        {d.options.map((o, k) => (
                          <div key={k} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_2rem] gap-2 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)_2rem]">
                            <Input placeholder={`Option ${k + 1}`} aria-label={`Option ${k + 1} label`} className="col-span-3 sm:col-span-1" data-testid={`d${i}-o${k}-label`} value={o.label} onChange={(e) => setOption(i, k, { label: e.target.value })} />
                            <Input placeholder="240000" aria-label={`Option ${k + 1} amount per year`} type="number" className="text-right tabular-nums" value={o.amount} onChange={(e) => setOption(i, k, { amount: e.target.value })} />
                            <Input placeholder="12" aria-label={`Option ${k + 1} term in months`} type="number" className="text-right tabular-nums" value={o.term} onChange={(e) => setOption(i, k, { term: e.target.value })} />
                            <IconButton aria-label={`Remove option ${k + 1}`} disabled={d.options.length <= 1}
                              onClick={() => setDecision(i, { options: d.options.filter((_, j) => j !== k) })}>
                              <X aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                            </IconButton>
                          </div>
                        ))}
                      </div>
                      <Button size="sm" variant="ghost" className="mt-2" onClick={() => setDecision(i, { options: [...d.options, blankOption()] })}>
                        <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />Add option
                      </Button>
                    </div>
                  </fieldset>
                ))}
                <Button onClick={() => setDecisions([...decisions, blankDecision(me)])}><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />Add another decision</Button>
              </div>
            </Section>
          </Panel>
        </form>

        {/* live summary */}
        <aside className="min-w-0">
          <div className="space-y-4 lg:sticky lg:top-0">
            <Panel>
              <PanelHeader title="Summary" />
              <nav aria-label="Sections" className="border-b border-border px-2 py-2">
                <ul>
                  {SECTIONS.map((s) => (
                    <li key={s}>
                      <a
                        href={`#${s.toLowerCase()}`} data-testid={`step-${s.toLowerCase()}`}
                        className="flex h-8 items-center gap-2 rounded-md px-2 text-sm text-fg hover:bg-hover"
                      >
                        {ok[s] ? <Check aria-label="Done" className="h-4 w-4 text-success" strokeWidth={2} /> : <Circle aria-label="To do" className="h-4 w-4 text-faint" strokeWidth={1.5} />}
                        {s}
                        <span className="ml-auto text-xs text-muted tabular-nums">
                          {s === 'Constraints' ? constraints.length : s === 'People' ? participants.length : s === 'Decisions' ? readyDecisions.length : ''}
                        </span>
                      </a>
                    </li>
                  ))}
                </ul>
              </nav>
              <dl className="divide-y divide-border px-4 text-sm">
                <div className="py-2.5">
                  <dt className="text-xs text-muted">Title</dt>
                  <dd className={cn('mt-0.5 font-medium', title ? 'text-fg' : 'text-faint')}>{title || 'Untitled'}</dd>
                </div>
                <div className="py-2.5">
                  <dt className="text-xs text-muted">Starts</dt>
                  <dd className="mt-0.5 text-fg tabular-nums">
                    {Number.isNaN(startDate.getTime()) ? '—' : startDate.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })} · {duration} min
                  </dd>
                </div>
                <div className="py-2.5">
                  <dt className="text-xs text-muted">People</dt>
                  <dd className="mt-0.5 text-fg">{participants.map(nameOf).join(', ')}</dd>
                </div>
                <div className="py-2.5">
                  <dt className="text-xs text-muted">Decisions</dt>
                  <dd className="mt-0.5 text-fg">{readyDecisions.map((d) => d.title).join(' · ') || <span className="text-faint">None yet</span>}</dd>
                </div>
                <div className="py-2.5">
                  <dt className="text-xs text-muted">Constraints</dt>
                  <dd className="mt-0.5 text-fg">{constraints.length ? plural(constraints.length, 'rule') : <span className="text-faint">None</span>}</dd>
                </div>
              </dl>
              <div className="space-y-2 border-t border-border p-4">
                <ErrorNote error={create.error} />
                <Button variant="primary" size="lg" className="w-full" disabled={!canCreate} loading={create.isPending} onClick={() => create.mutate()} data-testid="create">
                  Create Meenoe
                </Button>
                {!canCreate && <p className="text-xs text-muted">Needs a title and one decision with at least one option.</p>}
              </div>
            </Panel>
          </div>
        </aside>
      </div>
    </div>
  )
}

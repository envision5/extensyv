import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowRight, Check, Hand, RotateCcw, Snowflake } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import AgentsWorking from '../components/AgentsWorking'
import ChannelMessage from '../components/ChannelMessage'
import RoundHeader from '../components/RoundHeader'
import {
  Avatar, BackLink, Badge, Button, ErrorNote, Eyebrow, Field, Loading, Notice, PageHeader, Select, Textarea, buttonClass, cn,
} from '../components/ui'
import { decisionState, groupByRound, money } from '../lib/format'
import type { Decision, Meenoe, Message } from '../types'

const ROUNDS = [
  { code: 'R0', name: 'Sealed', hint: 'Mandates locked and sealed' },
  { code: 'R1', name: 'Reveal', hint: 'Each agent states its position' },
  { code: 'R2', name: 'Evidence', hint: 'Agents bring facts for and against' },
  { code: 'R3', name: 'Objections', hint: 'The strongest objections are raised' },
  { code: 'R4', name: 'Revision', hint: 'Positions are revised' },
  { code: '', name: 'Card', hint: 'One card goes to the decider' },
]

/** Where the latest pass stands: 0..4 for the rounds, 5 once a card is out or the decision is closed. */
function currentStep(d: Decision, messages: Message[]): number {
  if (d.phase === 'awaiting_human' || d.status === 'decided' || d.status === 'failed' || d.status === 'escalated') return 5
  const pass = messages.filter((m) => m.iteration === d.iteration && m.kind !== 'directive')
  const last = pass.length ? Math.max(...pass.map((m) => m.round)) : 0
  return Math.min(Math.max(last, 0), 4)
}

/** The deliberation's rounds as a horizontal track, marking the round in progress. */
function RoundTrack({ step, pass, live }: { step: number; pass: number; live: boolean }) {
  return (
    <div className="mt-6">
      <div className="mb-2 flex items-baseline justify-between">
        <Eyebrow>Deliberation{pass > 1 ? ` · pass ${pass}` : ''}</Eyebrow>
        <span className="text-caption text-muted" aria-live="polite">{ROUNDS[step].hint}</span>
      </div>
      <ol className="-mx-4 flex overflow-x-auto px-4" aria-label="Rounds" data-testid="round-track">
        {ROUNDS.map((r, i) => {
          const done = i < step
          const now = i === step
          return (
            <li key={r.name} aria-current={now ? 'step' : undefined} className="min-w-[5.5rem] flex-1">
              <div className={cn('h-[3px]', done ? 'bg-ink' : now ? 'bg-accent' : 'bg-rule')} />
              <div className="flex items-center gap-1 pt-2 pr-2">
                {done && <Check aria-hidden className="h-4 w-4 shrink-0 text-ink" strokeWidth={2} />}
                {now && live && <span aria-hidden className="h-2 w-2 shrink-0 rounded-full bg-accent motion-safe:animate-pulse" />}
                <span className={cn('text-caption whitespace-nowrap', now ? 'font-semibold text-ink' : done ? 'text-ink' : 'text-muted')}>
                  {r.code && <span className="mr-1 font-mono text-micro text-muted">{r.code}</span>}
                  {r.name}
                </span>
              </div>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

function Controls({ decision, meenoe, me }: { decision: Decision; meenoe: Meenoe; me: string }) {
  const qc = useQueryClient()
  const [pick, setPick] = useState(decision.options[0]?.id ?? '')
  const [note, setNote] = useState('')
  const [deciding, setDeciding] = useState(false)
  const refresh = () => { qc.invalidateQueries({ queryKey: ['decision', decision.id] }); qc.invalidateQueries({ queryKey: ['messages', decision.id] }); qc.invalidateQueries({ queryKey: ['cards'] }) }
  const takeover = useMutation({ mutationFn: () => api.takeover(decision.id), onSuccess: refresh })
  const resume = useMutation({ mutationFn: () => api.resume(decision.id), onSuccess: refresh })
  const decide = useMutation({ mutationFn: () => api.decide(decision.id, pick, note || undefined), onSuccess: () => { setDeciding(false); refresh() } })
  const sign = useMutation({ mutationFn: (role: string) => api.signoff(decision.id, role), onSuccess: refresh })
  const final = decision.status === 'decided' || decision.status === 'failed'
  const isDecider = decision.decider_id === me
  const isOwner = meenoe.owner_id === me
  const mineRoles = meenoe.participants.find((p) => p.user_id === me)?.roles ?? []
  const needed = meenoe.constraints.filter((c) => c.kind === 'required_signoff').map((c) => String(c.params.role))
  const canSign = needed.filter((r) => mineRoles.includes(r) && !decision.signoffs.includes(r))
  if (final && !canSign.length && !decision.signoffs.length) return null
  return (
    <div className="mt-4 space-y-4" data-testid="controls">
      <div className="flex flex-wrap items-center gap-2">
        {!final && isDecider && decision.phase !== 'takeover' && (
          <Button size="sm" onClick={() => takeover.mutate()} disabled={takeover.isPending} data-testid="takeover">
            <Hand aria-hidden className="h-4 w-4" strokeWidth={1.75} />Take over
          </Button>
        )}
        {!final && isDecider && decision.phase === 'takeover' && (
          <>
            <Button size="sm" variant="primary" onClick={() => resume.mutate()} disabled={resume.isPending} data-testid="handback">Hand back to agents</Button>
            <Button size="sm" onClick={() => setDeciding(!deciding)} aria-expanded={deciding} data-testid="decide-directly">Decide directly</Button>
          </>
        )}
        {!final && !isDecider && isOwner && decision.phase === 'idle' && (
          <Button size="sm" onClick={() => resume.mutate()} disabled={resume.isPending}>
            <RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.75} />Run again
          </Button>
        )}
        {!final && isDecider && decision.phase === 'idle' && (
          <Button size="sm" onClick={() => resume.mutate()} disabled={resume.isPending} data-testid="run-again">
            <RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.75} />Run again
          </Button>
        )}
        {canSign.map((role) => (
          <Button key={role} size="sm" variant="primary" onClick={() => sign.mutate(role)} disabled={sign.isPending} data-testid={`signoff-${role}`}>
            Sign off as {role}
          </Button>
        ))}
        {decision.signoffs.map((r) => (
          <span key={r} className="inline-flex min-h-11 items-center gap-1 text-caption font-medium text-approve" data-testid={`signed-${r}`}>
            <Check aria-hidden className="h-4 w-4" strokeWidth={2} />{r} sign-off
          </span>
        ))}
      </div>
      {deciding && (
        <div className="max-w-[60ch] space-y-4 border-y border-rule py-4">
          <Field label="Option">
            <Select value={pick} onChange={(e) => setPick(e.target.value)} data-testid="decide-option">
              {decision.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </Select>
          </Field>
          <Field label="Note" hint="Recorded in the ledger with the decision.">
            <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <Button variant="primary" onClick={() => decide.mutate()} disabled={decide.isPending} data-testid="decide-confirm">Record decision</Button>
        </div>
      )}
      <ErrorNote error={takeover.error ?? resume.error ?? decide.error ?? sign.error} />
    </div>
  )
}

export default function Room() {
  const { id = '' } = useParams()
  const me = useMyId()
  const qc = useQueryClient()
  const poll = usePollWhenOffline()
  const [params, setParams] = useSearchParams()
  const meenoe = useQuery({ queryKey: ['meenoe', id], queryFn: () => api.meenoe(id), refetchInterval: poll })
  const decisions = useQuery({ queryKey: ['decisions', id], queryFn: () => api.decisions(id), refetchInterval: poll })
  const selectedId = params.get('d') ?? decisions.data?.[0]?.id ?? ''
  const decision = useQuery({ queryKey: ['decision', selectedId], queryFn: () => api.decision(selectedId), enabled: !!selectedId, refetchInterval: poll })
  const messages = useQuery({ queryKey: ['messages', selectedId], queryFn: () => api.messages(selectedId), enabled: !!selectedId, refetchInterval: poll })
  const pendingCards = useQuery({ queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), refetchInterval: poll })
  const [text, setText] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const nearBottom = useRef(true)
  const say = useMutation({
    mutationFn: () => api.say(selectedId, text.trim()),
    onSuccess: () => { setText(''); qc.invalidateQueries({ queryKey: ['messages', selectedId] }) },
  })
  const freeze = useMutation({
    mutationFn: ({ uid, frozen }: { uid: string; frozen: boolean }) => (frozen ? api.unfreeze(id, uid) : api.freeze(id, uid)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['meenoe', id] }),
  })
  const groups = useMemo(() => groupByRound(messages.data ?? []), [messages.data])
  const iterations = new Set(groups.map((g) => g.iteration)).size
  const count = messages.data?.length ?? 0
  useEffect(() => {
    if (!nearBottom.current) return
    const smooth = !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    // scroll the thread only, never the page around it
    const el = scroller.current
    el?.scrollTo?.({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  }, [count])
  if (!meenoe.data) return <Loading />
  const m = meenoe.data
  const mine = m.participants.find((p) => p.user_id === me)
  const d = decision.data
  const final = d && (d.status === 'decided' || d.status === 'failed')
  const myCard = pendingCards.data?.find((c) => c.decision_id === selectedId)
  const canSpeak = !!mine && mine.authority_level !== 'informed' && !final
  const nameOf = (uid: string) => m.participants.find((p) => p.user_id === uid)?.name ?? uid
  const state = d ? decisionState(d.status, d.phase) : null
  return (
    <div>
      <PageHeader
        back={<BackLink to={`/meenoes/${id}`}>{m.title}</BackLink>}
        eyebrow={<div className="flex items-center gap-4"><Eyebrow>Room</Eyebrow><Badge tone={m.status === 'running' ? 'accent' : 'neutral'}>{m.status}</Badge></div>}
        title={m.title}
        actions={<Link to={`/meenoes/${id}/ledger`} className={buttonClass('secondary')}>Ledger</Link>}
      />
      <div className="grid gap-8 lg:grid-cols-[12rem_minmax(0,1fr)_16rem] xl:gap-12">
        {/* decisions */}
        <nav aria-label="Decisions" className="-mx-4 overflow-x-auto px-4 lg:mx-0 lg:overflow-visible lg:px-0">
          <Eyebrow className="mb-2 hidden lg:block">Decisions</Eyebrow>
          <ul className="flex gap-2 lg:flex-col lg:gap-0 lg:border-t lg:border-rule">
            {decisions.data?.map((x) => {
              const s = decisionState(x.status, x.phase)
              const active = x.id === selectedId
              return (
                <li key={x.id} className="shrink-0 lg:border-b lg:border-rule">
                  <button
                    onClick={() => setParams({ d: x.id })} data-testid={`thread-${x.title}`} aria-current={active ? 'true' : undefined}
                    className={cn(
                      'min-h-11 w-full rounded-md border px-4 py-2 text-left transition-colors lg:rounded-none lg:border-0 lg:border-l-2 lg:px-4 lg:py-4',
                      active ? 'border-accent bg-surface lg:bg-transparent' : 'border-rule hover:bg-sunken lg:border-transparent',
                    )}
                  >
                    <span className={cn('block text-body', active ? 'font-semibold text-ink' : 'text-ink')}>{x.title}</span>
                    <Badge tone={s.tone} className="mt-1">{s.label}</Badge>
                  </button>
                </li>
              )
            })}
          </ul>
        </nav>

        {/* the thread */}
        <section aria-labelledby="decision-heading" className="min-w-0">
          {d ? (
            <>
              <header>
                <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
                  <h2 id="decision-heading" className="font-serif text-title font-medium text-ink" data-testid="decision-title">{d.title}</h2>
                  {state && <Badge tone={state.tone} data-testid="decision-state">{state.label}</Badge>}
                </div>
                {d.description && <p className="mt-2 max-w-[68ch] text-body text-muted">{d.description}</p>}
                <p className="mt-2 text-caption text-muted">
                  Decider <span className="font-semibold text-ink">{nameOf(d.decider_id)}</span> · Pass <span className="tabular-nums">{Math.max(d.iteration, 1)}</span>
                </p>
                <RoundTrack step={currentStep(d, messages.data ?? [])} pass={Math.max(d.iteration, 1)} live={d.phase === 'running'} />
                {final && d.commitment && (
                  <Notice tone="approve" className="mt-6" data-testid="commitment">
                    Committed: {d.commitment.summary} · by {nameOf(d.commitment.committed_by)}
                  </Notice>
                )}
                {myCard && (
                  <Link
                    to="/inbox" data-testid="card-banner"
                    className="mt-6 flex min-h-11 items-center justify-between gap-4 rounded-md bg-warn-soft px-4 py-2 text-body text-ink hover:underline"
                  >
                    <span>A card is waiting for you on this decision.</span>
                    <span className="inline-flex items-center gap-2 font-semibold text-accent">Open inbox<ArrowRight aria-hidden className="h-4 w-4" strokeWidth={1.75} /></span>
                  </Link>
                )}
                <Controls decision={d} meenoe={m} me={me} />
              </header>

              <div
                ref={scroller} className="mt-6 max-w-[42rem] space-y-6 overflow-y-auto border-t border-rule pt-2 pb-4" style={{ maxHeight: '64vh' }}
                data-testid="thread" aria-label="Deliberation" tabIndex={0}
                onScroll={(e) => { const el = e.currentTarget; nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120 }}
              >
                {groups.map((g) => (
                  <div key={g.key} className="space-y-6">
                    {g.round >= 0 && <RoundHeader iteration={g.iteration} round={g.round} showIteration={iterations > 1} />}
                    {g.messages.map((x) => <ChannelMessage key={x.id} m={x} />)}
                  </div>
                ))}
                <AgentsWorking decisionId={d.id} nameOf={nameOf} />
                {count === 0 && <p className="py-12 text-body text-muted">Nothing yet. The agents speak when the Meenoe starts.</p>}
              </div>

              <footer className="max-w-[42rem] border-t border-ink pt-4">
                {canSpeak ? (
                  <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) say.mutate() }}>
                    <label htmlFor="composer" className="block text-caption font-semibold text-ink">Guide the agents as {mine!.name}</label>
                    <div className="flex items-end gap-2">
                      <Textarea
                        id="composer" rows={2} value={text} onChange={(e) => setText(e.target.value)} data-testid="composer"
                        aria-describedby="composer-hint"
                        placeholder="They reflect it in their next revision."
                        onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && text.trim()) say.mutate() }}
                      />
                      <Button variant="primary" type="submit" disabled={!text.trim() || say.isPending} data-testid="send">Send</Button>
                    </div>
                    <p id="composer-hint" className="text-micro text-muted">Ctrl or Cmd + Enter sends. Everyone in the Room sees it.</p>
                  </form>
                ) : (
                  <p className="text-body text-muted">{final ? 'This decision is closed.' : 'You are observing. Informed participants cannot intervene.'}</p>
                )}
                <ErrorNote error={say.error} />
              </footer>
            </>
          ) : (
            <p className="py-12 text-body text-muted">Pick a decision.</p>
          )}
        </section>

        {/* margin */}
        <aside className="space-y-8">
          <section aria-labelledby="agents-heading">
            <h2 id="agents-heading" className="border-b border-ink pb-2 text-micro font-semibold uppercase tracking-[0.06em] text-muted">Agents</h2>
            <ul className="divide-y divide-rule">
              {m.participants.map((p) => {
                const canFreeze = p.user_id === me || m.owner_id === me
                const frozen = p.agent_state === 'frozen'
                return (
                  <li key={p.user_id} className="flex items-center gap-2 py-2">
                    <Avatar name={p.name} agent />
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-caption font-semibold text-ink">{p.name}'s agent</div>
                      <div className="text-micro text-muted">
                        {d && p.user_id === d.decider_id ? 'decider' : p.authority_level}
                        {frozen && <span className="ml-2 font-semibold text-warn-ink">frozen</span>}
                      </div>
                    </div>
                    {canFreeze && p.authority_level !== 'informed' && (
                      <Button size="sm" variant="quiet" data-testid={`freeze-${p.user_id}`} aria-pressed={frozen}
                        onClick={() => freeze.mutate({ uid: p.user_id, frozen })}>
                        <Snowflake aria-hidden className="h-4 w-4" strokeWidth={1.75} />{frozen ? 'Unfreeze' : 'Freeze'}
                      </Button>
                    )}
                  </li>
                )
              })}
            </ul>
            <ErrorNote error={freeze.error} />
          </section>
          {d && (
            <section aria-labelledby="options-heading">
              <h2 id="options-heading" className="border-b border-ink pb-2 text-micro font-semibold uppercase tracking-[0.06em] text-muted">Options</h2>
              <ul className="divide-y divide-rule" data-testid="options">
                {d.options.map((o) => {
                  const chosen = d.chosen_option_id === o.id
                  return (
                    <li key={o.id} className="py-2">
                      <div className={cn('text-caption text-ink', chosen && 'font-semibold')}>{o.label}</div>
                      <div className="mt-1 flex flex-wrap gap-x-4 text-micro text-muted tabular-nums">
                        {o.amount != null && <span>{money(o.amount)}/yr</span>}
                        {o.term_months != null && <span>{o.term_months} mo</span>}
                        {o.amended && <span className="font-semibold uppercase tracking-[0.06em]">amended</span>}
                        {chosen && <span className="font-semibold uppercase tracking-[0.06em] text-approve">chosen</span>}
                      </div>
                    </li>
                  )
                })}
              </ul>
            </section>
          )}
          <section aria-labelledby="constraints-heading">
            <h2 id="constraints-heading" className="border-b border-ink pb-2 text-micro font-semibold uppercase tracking-[0.06em] text-muted">Constraints</h2>
            <ul className="divide-y divide-rule text-caption text-ink">
              {m.constraints.map((c, i) => <li key={i} className="py-2">{c.label}</li>)}
              {m.constraints.length === 0 && <li className="py-2 text-muted">None.</li>}
            </ul>
          </section>
        </aside>
      </div>
    </div>
  )
}

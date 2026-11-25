import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowRight, Check, CircleCheck, Hand, MessagesSquare, RotateCcw, Send, Snowflake } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { useWorkingAgents } from '../api/agentWork'
import { usePendingCards } from '../api/queries'
import AgentsWorking, { useNow } from '../components/AgentsWorking'
import ChannelMessage from '../components/ChannelMessage'
import RoundHeader from '../components/RoundHeader'
import RoundRail from '../components/RoundRail'
import {
  Avatar, Badge, Button, EmptyState, ErrorNote, Field, Kbd, Panel, PanelHeader, Select, Skeleton, SkeletonGroup,
  Textarea, cn,
} from '../components/ui'
import { STATION_LABEL, duration } from '../lib/agentSteps'
import { decisionState, groupByRound, money } from '../lib/format'
import type { Decision, Meenoe } from '../types'
import { useMeenoe } from './MeenoePage'

/** Takeover, hand-back, run-again, decide-directly and sign-off: what this person may do on this decision now. */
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
  const buttons = (!final && isDecider) || (!final && isOwner && decision.phase === 'idle') || canSign.length > 0 || decision.signoffs.length > 0
  if (!buttons) return null
  return (
    <section className="space-y-2 border-b border-border px-3 py-3" data-testid="controls" aria-label="Your controls">
      <div className="flex flex-wrap items-center gap-2">
        {!final && isDecider && decision.phase !== 'takeover' && (
          <Button size="sm" onClick={() => takeover.mutate()} loading={takeover.isPending} data-testid="takeover">
            <Hand aria-hidden className="h-4 w-4" strokeWidth={1.5} />Take over
          </Button>
        )}
        {!final && isDecider && decision.phase === 'takeover' && (
          <>
            <Button size="sm" variant="primary" onClick={() => resume.mutate()} loading={resume.isPending} data-testid="handback">Hand back to agents</Button>
            <Button size="sm" onClick={() => setDeciding(!deciding)} aria-expanded={deciding} data-testid="decide-directly">Decide directly</Button>
          </>
        )}
        {!final && !isDecider && isOwner && decision.phase === 'idle' && (
          <Button size="sm" onClick={() => resume.mutate()} loading={resume.isPending}>
            <RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.5} />Run again
          </Button>
        )}
        {!final && isDecider && decision.phase === 'idle' && (
          <Button size="sm" onClick={() => resume.mutate()} loading={resume.isPending} data-testid="run-again">
            <RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.5} />Run again
          </Button>
        )}
        {canSign.map((role) => (
          <Button key={role} size="sm" variant="primary" onClick={() => sign.mutate(role)} loading={sign.isPending} data-testid={`signoff-${role}`}>
            Sign off as {role}
          </Button>
        ))}
        {decision.signoffs.map((r) => (
          <Badge key={r} tone="success" icon={Check} data-testid={`signed-${r}`}>{r} sign-off</Badge>
        ))}
      </div>
      {deciding && (
        <div className="space-y-3 rounded-md border border-border bg-subtle/50 p-3">
          <Field label="Option">
            <Select value={pick} onChange={(e) => setPick(e.target.value)} data-testid="decide-option">
              {decision.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </Select>
          </Field>
          <Field label="Note" hint="Recorded in the ledger with the decision." optional>
            <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <Button size="sm" variant="primary" onClick={() => decide.mutate()} loading={decide.isPending} data-testid="decide-confirm">Record decision</Button>
        </div>
      )}
      <ErrorNote error={takeover.error ?? resume.error ?? decide.error ?? sign.error} />
    </section>
  )
}

/** Each participant's agent with what it is doing right now, and freeze / unfreeze where allowed. */
function AgentsPanel({ m, d, me }: { m: Meenoe; d?: Decision; me: string }) {
  const qc = useQueryClient()
  const working = useWorkingAgents()
  const now = useNow(working.length > 0)
  const freeze = useMutation({
    mutationFn: ({ uid, frozen }: { uid: string; frozen: boolean }) => (frozen ? api.unfreeze(m.id, uid) : api.freeze(m.id, uid)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['meenoe', m.id] }),
  })
  return (
    <section aria-labelledby="agents-heading">
      <PanelHeader id="agents-heading" title="Agents" action={<span className="text-xs text-muted tabular-nums">{working.filter((w) => w.decision_id === d?.id).length} working</span>} />
      <ul className="divide-y divide-border">
        {m.participants.map((p) => {
          const canFreeze = p.user_id === me || m.owner_id === me
          const frozen = p.agent_state === 'frozen'
          const w = working.find((x) => x.user_id === p.user_id && (!d || x.decision_id === d.id))
          return (
            <li key={p.user_id} className="flex items-center gap-2.5 px-3 py-2">
              <Avatar name={p.name} agent userId={p.user_id} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-fg" title={`${p.name}'s agent`}>{p.name}</div>
                <div className="flex items-center gap-1.5 truncate text-xs text-muted">
                  {frozen ? (
                    <><Snowflake aria-hidden className="h-3 w-3 text-info" strokeWidth={1.75} />Frozen</>
                  ) : w ? (
                    <>
                      <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-info motion-safe:animate-pulse-dot" />
                      <span className="truncate">{STATION_LABEL[w.station] ?? w.station}</span>
                      <span className="font-mono tabular-nums">{duration((now - w.started_at) / 1000)}</span>
                    </>
                  ) : (
                    <><span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-faint" />Agent idle · {d && p.user_id === d.decider_id ? 'decider' : p.authority_level}</>
                  )}
                </div>
              </div>
              {canFreeze && p.authority_level !== 'informed' && (
                <Button size="sm" variant="ghost" data-testid={`freeze-${p.user_id}`} aria-pressed={frozen}
                  onClick={() => freeze.mutate({ uid: p.user_id, frozen })} aria-label={`${frozen ? 'Unfreeze' : 'Freeze'} ${p.name}'s agent`}>
                  <Snowflake aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{frozen ? 'Unfreeze' : 'Freeze'}
                </Button>
              )}
            </li>
          )
        })}
      </ul>
      <div className="px-3 empty:hidden"><ErrorNote error={freeze.error} /></div>
    </section>
  )
}

function ThreadSkeleton() {
  return (
    <SkeletonGroup className="space-y-5 p-4" label="Loading the deliberation">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex gap-3">
          <Skeleton className="h-7 w-7 rounded-full" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-3 w-40" />
            <Skeleton className="h-3" style={{ width: `${88 - i * 12}%` }} />
            <Skeleton className="h-3 w-1/2" />
          </div>
        </div>
      ))}
    </SkeletonGroup>
  )
}

export default function Room() {
  const { id = '' } = useParams()
  const me = useMyId()
  const qc = useQueryClient()
  const poll = usePollWhenOffline()
  const [params, setParams] = useSearchParams()
  const meenoe = useMeenoe(id)
  const decisions = useQuery({ queryKey: ['decisions', id], queryFn: () => api.decisions(id), refetchInterval: poll })
  const selectedId = params.get('d') ?? decisions.data?.[0]?.id ?? ''
  const decision = useQuery({ queryKey: ['decision', selectedId], queryFn: () => api.decision(selectedId), enabled: !!selectedId, refetchInterval: poll })
  const messages = useQuery({ queryKey: ['messages', selectedId], queryFn: () => api.messages(selectedId), enabled: !!selectedId, refetchInterval: poll })
  const pendingCards = usePendingCards()
  const working = useWorkingAgents()
  const [text, setText] = useState('')
  const [announce, setAnnounce] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const nearBottom = useRef(true)
  const seen = useRef(0)
  const say = useMutation({
    mutationFn: () => api.say(selectedId, text.trim()),
    onSuccess: () => { setText(''); qc.invalidateQueries({ queryKey: ['messages', selectedId] }) },
  })
  const groups = useMemo(() => groupByRound(messages.data ?? []), [messages.data])
  const iterations = new Set(groups.map((g) => g.iteration)).size
  const count = messages.data?.length ?? 0
  useEffect(() => {
    if (count > seen.current && seen.current > 0) {
      const last = messages.data?.[count - 1]
      if (last) setAnnounce(`New ${last.kind} from ${last.actor_kind === 'agent' ? `${last.actor_name}'s agent` : last.actor_name}`)
    }
    seen.current = count
    if (!nearBottom.current) return
    const smooth = !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const el = scroller.current
    el?.scrollTo?.({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  }, [count, messages.data])
  useEffect(() => { seen.current = 0 }, [selectedId])

  const m = meenoe.data
  if (!m) return <ThreadSkeleton />
  if (m.status === 'setup' || m.status === 'locked') {
    return (
      <Panel>
        <EmptyState icon={MessagesSquare} title="The Room opens when the Meenoe starts">
          Agents deliberate here in rounds: sealed positions, reveal, evidence, objections, revision, then one card to the decider.
        </EmptyState>
      </Panel>
    )
  }
  const mine = m.participants.find((p) => p.user_id === me)
  const d = decision.data
  const final = d && (d.status === 'decided' || d.status === 'failed')
  const myCard = pendingCards.data?.find((c) => c.decision_id === selectedId)
  const canSpeak = !!mine && mine.authority_level !== 'informed' && !final
  const nameOf = (uid: string) => m.participants.find((p) => p.user_id === uid)?.name ?? uid
  const state = d ? decisionState(d.status, d.phase) : null
  const send = () => { if (text.trim() && !say.isPending) say.mutate() }

  return (
    <div className="grid gap-4 lg:h-[calc(100dvh-244px)] lg:min-h-[560px] lg:grid-cols-[13.5rem_minmax(0,1fr)_17rem]">
      {/* decisions */}
      <nav aria-label="Decisions" className="min-w-0 lg:overflow-y-auto">
        <h2 className="mb-1.5 hidden px-1 text-xs font-medium text-muted lg:block">Decisions</h2>
        <ul className="scrollbar-none flex gap-2 overflow-x-auto lg:flex-col lg:gap-0.5 lg:overflow-visible">
          {decisions.isPending && [0, 1].map((i) => <li key={i}><Skeleton className="h-12 w-48 rounded-md lg:w-full" /></li>)}
          {decisions.data?.map((x) => {
            const s = decisionState(x.status, x.phase)
            const active = x.id === selectedId
            return (
              <li key={x.id} className="shrink-0 lg:shrink">
                <button
                  onClick={() => setParams({ d: x.id }, { replace: true })} data-testid={`thread-${x.title}`} aria-current={active ? 'true' : undefined}
                  className={cn(
                    'relative w-full min-w-44 rounded-md border px-2.5 py-2 text-left transition-colors lg:min-w-0',
                    active ? 'border-border-strong bg-panel shadow-panel' : 'border-transparent text-muted hover:bg-hover',
                    'max-lg:border-border',
                  )}
                >
                  <span className={cn('block truncate text-sm', active ? 'font-medium text-fg' : 'text-fg')}>{x.title}</span>
                  <Badge tone={s.tone} className="mt-1">{s.label}</Badge>
                </button>
              </li>
            )
          })}
        </ul>
      </nav>

      {/* the thread */}
      <Panel className="flex min-h-[60vh] min-w-0 flex-col overflow-hidden lg:min-h-0">
        {d ? (
          <>
            <header className="border-b border-border px-4 pt-3 pb-3">
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                <h2 className="text-lg font-semibold text-fg" data-testid="decision-title">{d.title}</h2>
                {state && <Badge tone={state.tone} data-testid="decision-state">{state.label}</Badge>}
              </div>
              <p className="mt-0.5 text-sm text-muted">
                Decider <span className="text-fg">{nameOf(d.decider_id)}</span> · pass <span className="tabular-nums">{Math.max(d.iteration, 1)}</span>
                {d.description && <> · {d.description}</>}
              </p>
            </header>
            <RoundRail decision={d} messages={messages.data ?? []} working={working} nameOf={nameOf} />
            {(myCard || (final && d.commitment)) && (
              <div className="space-y-2 border-b border-border px-3 py-2">
                {final && d.commitment && (
                  <p data-testid="commitment" title={d.commitment.summary} className="flex items-center gap-2 text-sm text-fg">
                    <CircleCheck aria-hidden className="h-4 w-4 shrink-0 text-success" strokeWidth={1.5} />
                    <span className="truncate"><span className="font-medium">Committed</span> by {nameOf(d.commitment.committed_by)}: {d.commitment.summary}</span>
                  </p>
                )}
                {myCard && (
                  <Link
                    to={`/inbox?item=card-${myCard.id}`} data-testid="card-banner"
                    className="flex min-h-9 items-center justify-between gap-3 rounded-md border border-warning/40 bg-warning-subtle px-3 py-1.5 text-sm text-fg hover:border-warning"
                  >
                    <span className="flex items-center gap-2"><CircleCheck aria-hidden className="h-4 w-4 text-warning" strokeWidth={1.5} />A card is waiting for your decision.</span>
                    <span className="inline-flex items-center gap-1 font-medium">Open card<ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} /></span>
                  </Link>
                )}
              </div>
            )}
            <div
              ref={scroller} className="min-h-0 flex-1 space-y-1 overflow-y-auto px-1 py-2 max-lg:max-h-[70vh]"
              data-testid="thread" aria-label="Deliberation" tabIndex={0} role="log"
              onScroll={(e) => { const el = e.currentTarget; nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120 }}
            >
              {messages.isPending && <ThreadSkeleton />}
              {groups.map((g) => (
                <div key={g.key} className="space-y-1">
                  {g.round >= 0 && <RoundHeader iteration={g.iteration} round={g.round} showIteration={iterations > 1} />}
                  {g.messages.map((x) => <ChannelMessage key={x.id} m={x} />)}
                </div>
              ))}
              <div className="px-2"><AgentsWorking decisionId={d.id} nameOf={nameOf} /></div>
              {!messages.isPending && count === 0 && (
                <EmptyState compact icon={MessagesSquare} title="Nothing said yet">The agents speak as soon as the deliberation runs.</EmptyState>
              )}
            </div>
            <span className="sr-only" aria-live="polite">{announce}</span>
            <footer className="border-t border-border p-3">
              {canSpeak ? (
                <form onSubmit={(e) => { e.preventDefault(); send() }}>
                  <label htmlFor="composer" className="sr-only">Guide the agents as {mine!.name}</label>
                  <div className="flex items-end gap-2 rounded-md border border-border-strong bg-panel p-1.5 focus-within:border-accent">
                    <Textarea
                      id="composer" rows={2} value={text} onChange={(e) => setText(e.target.value)} data-testid="composer"
                      aria-describedby="composer-hint" placeholder={`Guide the agents as ${mine!.name}…`}
                      className="resize-none border-0 bg-transparent px-1.5 py-1 shadow-none focus-visible:ring-0"
                      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send() } }}
                    />
                    <Button variant="primary" type="submit" disabled={!text.trim()} loading={say.isPending} data-testid="send">
                      {!say.isPending && <Send aria-hidden className="h-4 w-4" strokeWidth={1.5} />}Send
                    </Button>
                  </div>
                  <p id="composer-hint" className="mt-1.5 text-xs text-muted"><Kbd>Ctrl</Kbd> <Kbd>Enter</Kbd> sends. Everyone in the Room sees it; the agents reflect it in their next revision.</p>
                </form>
              ) : (
                <p className="text-sm text-muted">{final ? 'This decision is closed.' : 'You are observing. Informed participants cannot intervene.'}</p>
              )}
              <ErrorNote error={say.error} />
            </footer>
          </>
        ) : decision.isPending && selectedId ? <ThreadSkeleton /> : (
          <EmptyState icon={MessagesSquare} title="Pick a decision">Each decision has its own deliberation.</EmptyState>
        )}
      </Panel>

      {/* agents, controls, options */}
      <Panel className="min-w-0 lg:overflow-y-auto">
        {d && <Controls key={d.id} decision={d} meenoe={m} me={me} />}
        <AgentsPanel m={m} d={d} me={me} />
        {d && (
          <section aria-labelledby="options-heading" className="border-t border-border">
            <PanelHeader id="options-heading" title="Options" />
            <ul className="divide-y divide-border" data-testid="options">
              {d.options.map((o) => {
                const chosen = d.chosen_option_id === o.id
                return (
                  <li key={o.id} className="px-3 py-2">
                    <div className={cn('flex items-start gap-1.5 text-sm text-fg', chosen && 'font-medium')}>
                      {chosen && <Check aria-label="Chosen" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" strokeWidth={2} />}{o.label}
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted tabular-nums">
                      {o.amount != null && <span>{money(o.amount)}/yr</span>}
                      {o.term_months != null && <span>{o.term_months === 0 ? 'monthly' : `${o.term_months} mo`}</span>}
                      {o.amended && <span>amended</span>}
                      {chosen && <span className="text-success">chosen</span>}
                    </div>
                  </li>
                )
              })}
            </ul>
          </section>
        )}
        <section aria-labelledby="constraints-heading" className="border-t border-border">
          <PanelHeader id="constraints-heading" title="Constraints" />
          <ul className="divide-y divide-border text-sm text-fg">
            {m.constraints.map((c, i) => <li key={i} className="px-3 py-2">{c.label}</li>)}
            {m.constraints.length === 0 && <li className="px-3 py-2 text-muted">None.</li>}
          </ul>
        </section>
      </Panel>
    </div>
  )
}

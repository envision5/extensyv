import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import AgentsWorking from '../components/AgentsWorking'
import ChannelMessage from '../components/ChannelMessage'
import RoundHeader from '../components/RoundHeader'
import { Avatar, Badge, Button, ErrorNote, Panel, Select, Textarea, cn } from '../components/ui'
import { decisionState, groupByRound, money } from '../lib/format'
import type { Decision, Meenoe } from '../types'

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
  if (final && !canSign.length) return null

  return (
    <div className="space-y-3" data-testid="controls">
      <div className="flex flex-wrap items-center gap-2">
        {!final && isDecider && decision.phase !== 'takeover' && (
          <Button size="sm" variant="warn" onClick={() => takeover.mutate()} disabled={takeover.isPending} data-testid="takeover">Take over</Button>
        )}
        {!final && isDecider && decision.phase === 'takeover' && (
          <>
            <Button size="sm" variant="primary" onClick={() => resume.mutate()} disabled={resume.isPending} data-testid="handback">Hand back to agents</Button>
            <Button size="sm" onClick={() => setDeciding(!deciding)} data-testid="decide-directly">Decide directly</Button>
          </>
        )}
        {!final && !isDecider && isOwner && decision.phase === 'idle' && (
          <Button size="sm" onClick={() => resume.mutate()} disabled={resume.isPending}>Run again</Button>
        )}
        {!final && isDecider && decision.phase === 'idle' && (
          <Button size="sm" onClick={() => resume.mutate()} disabled={resume.isPending} data-testid="run-again">Run again</Button>
        )}
        {canSign.map((role) => (
          <Button key={role} size="sm" variant="primary" onClick={() => sign.mutate(role)} disabled={sign.isPending} data-testid={`signoff-${role}`}>
            Sign off as {role}
          </Button>
        ))}
        {decision.signoffs.map((r) => <Badge key={r} tone="green">✓ {r} sign-off</Badge>)}
      </div>
      {deciding && (
        <div className="space-y-2 rounded-lg bg-slate-50 p-3 ring-1 ring-slate-200">
          <Select value={pick} onChange={(e) => setPick(e.target.value)} data-testid="decide-option">
            {decision.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </Select>
          <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (recorded in the ledger)" />
          <Button variant="primary" size="sm" onClick={() => decide.mutate()} disabled={decide.isPending} data-testid="decide-confirm">Record decision</Button>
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
  const bottom = useRef<HTMLDivElement>(null)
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
  useEffect(() => { if (nearBottom.current) bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [count])

  if (!meenoe.data) return <p className="text-sm text-slate-500">Loading…</p>
  const m = meenoe.data
  const mine = m.participants.find((p) => p.user_id === me)
  const d = decision.data
  const final = d && (d.status === 'decided' || d.status === 'failed')
  const myCard = pendingCards.data?.find((c) => c.decision_id === selectedId)
  const canSpeak = !!mine && mine.authority_level !== 'informed' && !final
  const nameOf = (uid: string) => m.participants.find((p) => p.user_id === uid)?.name ?? uid

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <Link to={`/meenoes/${id}`} className="text-sm text-indigo-600 hover:underline">← {m.title}</Link>
          <h1 className="text-xl font-semibold text-slate-900">Room <Badge tone={m.status === 'running' ? 'indigo' : 'slate'}>{m.status}</Badge></h1>
        </div>
        <Link to={`/meenoes/${id}/ledger`}><Button size="sm">Ledger</Button></Link>
      </div>

      <div className="grid gap-4 lg:grid-cols-[14rem_1fr_18rem]">
        {/* threads */}
        <nav aria-label="Decisions" className="space-y-2">
          {decisions.data?.map((x) => {
            const s = decisionState(x.status, x.phase)
            return (
              <button
                key={x.id} onClick={() => setParams({ d: x.id })} data-testid={`thread-${x.title}`}
                className={cn('w-full rounded-xl p-3 text-left ring-1 transition', x.id === selectedId ? 'bg-white ring-indigo-400 shadow-sm' : 'bg-white/60 ring-slate-200 hover:bg-white')}
              >
                <div className="text-sm font-medium text-slate-900"># {x.title}</div>
                <Badge tone={s.tone} className="mt-1.5">{s.label}</Badge>
              </button>
            )
          })}
        </nav>

        {/* thread */}
        <section className="flex min-h-[32rem] flex-col rounded-xl bg-slate-100/70 ring-1 ring-slate-200">
          {d ? (
            <>
              <header className="space-y-2 border-b border-slate-200 bg-white px-4 py-3 rounded-t-xl">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="font-semibold text-slate-900" data-testid="decision-title">{d.title}</h2>
                  <Badge tone={decisionState(d.status, d.phase).tone} data-testid="decision-state">{decisionState(d.status, d.phase).label}</Badge>
                </div>
                {d.description && <p className="text-sm text-slate-600">{d.description}</p>}
                <p className="text-xs text-slate-500">Decider: <span className="font-medium text-slate-700">{nameOf(d.decider_id)}</span> · Pass {Math.max(d.iteration, 1)}</p>
                {final && d.commitment && (
                  <div className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900 ring-1 ring-emerald-200" data-testid="commitment">
                    Committed: {d.commitment.summary} · by {nameOf(d.commitment.committed_by)}
                  </div>
                )}
                {myCard && (
                  <Link to="/inbox" className="flex items-center justify-between rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200" data-testid="card-banner">
                    <span>A card is waiting for you on this decision.</span><span className="font-medium">Open inbox →</span>
                  </Link>
                )}
                <Controls decision={d} meenoe={m} me={me} />
              </header>

              <div
                ref={scroller} className="flex-1 space-y-3 overflow-y-auto px-4 py-4" style={{ maxHeight: '60vh' }} data-testid="thread"
                onScroll={(e) => { const el = e.currentTarget; nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120 }}
              >
                {groups.map((g) => (
                  <div key={g.key} className="space-y-3">
                    {g.round >= 0 && <RoundHeader iteration={g.iteration} round={g.round} showIteration={iterations > 1} />}
                    {g.messages.map((x) => <ChannelMessage key={x.id} m={x} />)}
                  </div>
                ))}
                <AgentsWorking decisionId={d.id} nameOf={nameOf} />
                {count === 0 && <p className="py-10 text-center text-sm text-slate-400">Nothing yet. The agents speak when the Meenoe starts.</p>}
                <div ref={bottom} />
              </div>

              <footer className="border-t border-slate-200 bg-white p-3 rounded-b-xl">
                {canSpeak ? (
                  <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) say.mutate() }}>
                    <Textarea
                      rows={2} value={text} onChange={(e) => setText(e.target.value)} data-testid="composer"
                      placeholder={`Guide the agents as ${mine!.name}. They reflect it in their next revision.`}
                      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && text.trim()) say.mutate() }}
                    />
                    <Button variant="primary" type="submit" disabled={!text.trim() || say.isPending} data-testid="send">Send</Button>
                  </form>
                ) : (
                  <p className="text-sm text-slate-400">{final ? 'This decision is closed.' : 'You are observing. Informed participants cannot intervene.'}</p>
                )}
                <ErrorNote error={say.error} />
              </footer>
            </>
          ) : (
            <p className="p-8 text-sm text-slate-400">Pick a decision.</p>
          )}
        </section>

        {/* side */}
        <aside className="space-y-4">
          <Panel title="Agents">
            <ul className="space-y-2.5">
              {m.participants.map((p) => {
                const canFreeze = p.user_id === me || m.owner_id === me
                return (
                  <li key={p.user_id} className="flex items-center gap-2 text-sm">
                    <Avatar name={p.name} agent />
                    <div className="min-w-0 flex-1">
                      <div className="truncate font-medium text-slate-900">{p.name}'s agent</div>
                      <div className="text-xs text-slate-500">{d && p.user_id === d.decider_id ? 'decider' : p.authority_level}</div>
                    </div>
                    {p.agent_state === 'frozen' && <Badge tone="violet">frozen</Badge>}
                    {canFreeze && p.authority_level !== 'informed' && (
                      <Button size="sm" variant="ghost" data-testid={`freeze-${p.user_id}`}
                        onClick={() => freeze.mutate({ uid: p.user_id, frozen: p.agent_state === 'frozen' })}>
                        {p.agent_state === 'frozen' ? 'Unfreeze' : 'Freeze'}
                      </Button>
                    )}
                  </li>
                )
              })}
            </ul>
            <ErrorNote error={freeze.error} />
          </Panel>
          {d && (
            <Panel title="Options">
              <ul className="space-y-2 text-sm" data-testid="options">
                {d.options.map((o) => (
                  <li key={o.id} className={cn('rounded-lg p-2 ring-1', d.chosen_option_id === o.id ? 'bg-emerald-50 ring-emerald-300' : 'bg-slate-50 ring-slate-200')}>
                    <div className="font-medium text-slate-900">{o.label}</div>
                    <div className="mt-0.5 flex flex-wrap gap-1.5 text-xs text-slate-500">
                      {o.amount != null && <span>{money(o.amount)}/yr</span>}
                      {o.term_months != null && <span>{o.term_months} mo</span>}
                      {o.amended && <Badge tone="violet">amended</Badge>}
                      {d.chosen_option_id === o.id && <Badge tone="green">chosen</Badge>}
                    </div>
                  </li>
                ))}
              </ul>
            </Panel>
          )}
          <Panel title="Constraints">
            <ul className="space-y-1.5 text-xs text-slate-600">{m.constraints.map((c, i) => <li key={i}>▪ {c.label}</li>)}</ul>
          </Panel>
        </aside>
      </div>
    </div>
  )
}

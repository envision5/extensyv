import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ArrowRight, Check, CircleCheck, FileText, Hand, Layers, MessagesSquare, RotateCcw, Send, Snowflake } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { useWorkingAgents } from '../api/agentWork'
import { usePendingCards } from '../api/queries'
import AgentsWorking, { useNow } from '../components/AgentsWorking'
import ChannelMessage from '../components/ChannelMessage'
import RoundHeader from '../components/RoundHeader'
import RoundRail, { Rail, type RailStep } from '../components/RoundRail'
import { LiveConversation } from '../components/formats/Outcome'
import FormatStateChip from '../components/formats/FormatStateChip'
import VotesPanel from '../components/governance/VotesList'
import ExportPreview from '../components/governance/ExportPreview'
import {
  Avatar, Badge, Button, EmptyState, ErrorNote, Field, Kbd, Panel, PanelHeader, Select, Skeleton, SkeletonGroup, Textarea, cn,
} from '../components/ui'
import { STATION_LABEL, duration } from '../lib/agentSteps'
import { decisionState, formatLabel, groupByRound, money } from '../lib/format'
import { isDecisionFormat } from '../lib/extensyv'
import type { Decision, FormatEntry, FormatView, Extensyv, Message } from '../types'
import { useFormatView, useExtensyv } from './ExtensyvPage'

/** Takeover, hand-back, run-again, decide-directly and sign-off: what this person may do on this decision now. */
function Controls({ decision, extensyv, me }: { decision: Decision; extensyv: Extensyv; me: string }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [pick, setPick] = useState(decision.options[0]?.id ?? '')
  const [note, setNote] = useState('')
  const [deciding, setDeciding] = useState(false)
  const [resolution, setResolution] = useState(false)
  const refresh = () => { qc.invalidateQueries({ queryKey: ['decision', decision.id] }); qc.invalidateQueries({ queryKey: ['messages', decision.id] }); qc.invalidateQueries({ queryKey: ['cards'] }) }
  const takeover = useMutation({ mutationFn: () => api.takeover(decision.id), onSuccess: refresh })
  const resume = useMutation({ mutationFn: () => api.resume(decision.id), onSuccess: refresh })
  const decide = useMutation({ mutationFn: () => api.decide(decision.id, pick, note || undefined), onSuccess: () => { setDeciding(false); refresh() } })
  const sign = useMutation({ mutationFn: (role: string) => api.signoff(decision.id, role), onSuccess: refresh })
  const final = decision.status === 'decided' || decision.status === 'failed'
  const voting = !!decision.rule && decision.rule !== 'single'
  const isDecider = decision.decider_id === me && !voting
  const isOwner = extensyv.owner_id === me
  const mineRoles = extensyv.participants.find((p) => p.user_id === me)?.roles ?? []
  const needed = extensyv.constraints.filter((c) => c.kind === 'required_signoff').map((c) => String(c.params.role))
  const canSign = needed.filter((r) => mineRoles.includes(r) && !decision.signoffs.includes(r))
  const showResolution = decision.status === 'decided' && !voting
  const buttons = (!final && isDecider) || (!final && isOwner && decision.phase === 'idle') || canSign.length > 0 || decision.signoffs.length > 0 || showResolution
  if (!buttons) return null
  return (
    <section className="space-y-2 border-b border-border px-3 py-3" data-testid="controls" aria-label={t('room.controls')}>
      <div className="flex flex-wrap items-center gap-2">
        {!final && isDecider && decision.phase !== 'takeover' && (
          <Button size="sm" onClick={() => takeover.mutate()} loading={takeover.isPending} data-testid="takeover">
            <Hand aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('room.takeOver')}
          </Button>
        )}
        {!final && isDecider && decision.phase === 'takeover' && (
          <>
            <Button size="sm" variant="primary" onClick={() => resume.mutate()} loading={resume.isPending} data-testid="handback">{t('room.handBack')}</Button>
            <Button size="sm" onClick={() => setDeciding(!deciding)} aria-expanded={deciding} data-testid="decide-directly">{t('room.decideDirectly')}</Button>
          </>
        )}
        {!final && (isDecider || (isOwner && !isDecider)) && decision.phase === 'idle' && (
          <Button size="sm" onClick={() => resume.mutate()} loading={resume.isPending} data-testid={isDecider ? 'run-again' : undefined}>
            <RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('room.runAgain')}
          </Button>
        )}
        {canSign.map((role) => (
          <Button key={role} size="sm" variant="primary" onClick={() => sign.mutate(role)} loading={sign.isPending} data-testid={`signoff-${role}`}>
            {t('room.signOffAs', { role })}
          </Button>
        ))}
        {decision.signoffs.map((r) => (
          <Badge key={r} tone="success" icon={Check} data-testid={`signed-${r}`}>{t('room.signedOff', { role: r })}</Badge>
        ))}
        {showResolution && (
          <Button size="sm" variant="ghost" onClick={() => setResolution(true)} data-testid="resolution"><FileText aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('governance.resolution')}</Button>
        )}
      </div>
      {deciding && (
        <div className="space-y-3 rounded-md border border-border bg-subtle/50 p-3">
          <Field label={t('room.option')}>
            <Select value={pick} onChange={(e) => setPick(e.target.value)} data-testid="decide-option">
              {decision.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
            </Select>
          </Field>
          <Field label={t('room.note')} hint={t('room.noteHint')} optional>
            <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <Button size="sm" variant="primary" onClick={() => decide.mutate()} loading={decide.isPending} data-testid="decide-confirm">{t('room.recordDecision')}</Button>
        </div>
      )}
      <ErrorNote error={takeover.error ?? resume.error ?? decide.error ?? sign.error} />
      {showResolution && <ExportPreview open={resolution} onClose={() => setResolution(false)} title={t('governance.resolutionTitle', { title: decision.title })}
        htmlUrl={api.resolutionUrl(decision.id, 'html')} pdfUrl={api.resolutionUrl(decision.id, 'pdf')} />}
    </section>
  )
}

/** Each participant's agent with what it is doing right now, and freeze / unfreeze where allowed. */
function AgentsPanel({ m, d, me }: { m: Extensyv; d?: Decision; me: string }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const working = useWorkingAgents()
  const now = useNow(working.length > 0)
  const freeze = useMutation({
    mutationFn: ({ uid, frozen }: { uid: string; frozen: boolean }) => (frozen ? api.unfreeze(m.id, uid) : api.freeze(m.id, uid)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['extensyv', m.id] }),
  })
  return (
    <section aria-labelledby="agents-heading">
      <PanelHeader id="agents-heading" title={t('room.agents')} action={<span className="text-xs text-muted tabular-nums">{t('room.working', { count: working.filter((w) => !d || w.decision_id === d.id).length })}</span>} />
      <ul className="divide-y divide-border">
        {m.participants.map((p) => {
          const canFreeze = p.user_id === me || m.owner_id === me
          const frozen = p.agent_state === 'frozen'
          const w = working.find((x) => x.user_id === p.user_id && (!d || x.decision_id === d.id))
          return (
            <li key={p.user_id} className="flex items-center gap-2.5 px-3 py-2">
              <Avatar name={p.name} agent userId={p.user_id} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-fg" title={t('room.agentOf', { name: p.name })}>{p.name}</div>
                <div className="flex items-center gap-1.5 truncate text-xs text-muted">
                  {frozen ? (
                    <><Snowflake aria-hidden className="h-3 w-3 text-info" strokeWidth={1.75} />{t('extensyv.agent.frozen')}</>
                  ) : w ? (
                    <>
                      <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-info motion-safe:animate-pulse-dot" />
                      <span className="truncate">{STATION_LABEL[w.station] ?? w.station}</span>
                      <span className="font-mono tabular-nums">{duration((now - w.started_at) / 1000)}</span>
                    </>
                  ) : (
                    <><span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-faint" />{t('room.idle', { role: d && p.user_id === d.decider_id ? t('authority.decider').toLowerCase() : t(`authority.${p.authority_level}`).toLowerCase() })}</>
                  )}
                </div>
              </div>
              {canFreeze && p.authority_level !== 'informed' && (
                <Button size="sm" variant="ghost" data-testid={`freeze-${p.user_id}`} aria-pressed={frozen}
                  onClick={() => freeze.mutate({ uid: p.user_id, frozen })} aria-label={t(frozen ? 'room.unfreezeNamed' : 'room.freezeNamed', { name: p.name })}>
                  <Snowflake aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} />{frozen ? t('room.unfreeze') : t('room.freeze')}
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
    <SkeletonGroup className="space-y-5 p-4">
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

/** A format entry as a Room message, so formats read with the same components as deliberations. */
const entryMessage = (e: FormatEntry): Message => ({
  id: e.id, seq: 0, extensyv_id: e.extensyv_id, decision_id: '', actor_id: e.actor_kind === 'agent' ? `agent:${e.user_id}` : e.user_id,
  actor_kind: e.actor_kind, actor_name: e.name, iteration: 1, round: e.round, kind: e.kind as Message['kind'], content: e.content,
  metadata: {}, created_at: e.created_at,
})
const roundName = (spec: string | undefined, n: number) => (spec ? spec.replace(/^R\d+\s*/, '') : `R${n}`)

/** The format's own thread: entries round by round, labelled from the format's spec. */
function FormatThread({ m, v }: { m: Extensyv; v: FormatView }) {
  const { t } = useTranslation()
  const working = useWorkingAgents()
  const nameOf = (uid: string) => m.participants.find((p) => p.user_id === uid)?.name ?? uid
  const ledger = useQuery({ queryKey: ['ledger', m.id, 'room'], queryFn: () => api.ledger(m.id) })
  const byRound = useMemo(() => {
    const out = new Map<number, FormatEntry[]>()
    for (const e of v.entries) out.set(e.round, [...(out.get(e.round) ?? []), e])
    return [...out.entries()].sort((a, b) => a[0] - b[0])
  }, [v.entries])
  const last = byRound.length ? byRound[byRound.length - 1][0] : -1
  const done = v.state === 'outcome_ready' || v.state === 'approved'
  const steps: RailStep[] = v.spec.rounds.map((r, i) => ({
    key: `r${i}`, name: roundName(r, i), hint: r,
    state: done || i < last ? 'done' : i === last || (last < 0 && i === 0 && v.state === 'running') ? 'current' : 'todo',
    agents: v.state === 'running' && i === Math.max(last, 0) ? working.filter((w) => w.decision_id == null || w.decision_id === '').map((w) => ({ key: w.key, user_id: w.user_id })) : [],
  }))
  steps.push({ key: 'outcome', name: t(`formats.kind.${v.spec.artifact ?? 'shortlist'}`, { defaultValue: v.spec.artifact ?? '' }), hint: t('room.outcomeStep'), state: v.state === 'approved' ? 'done' : v.state === 'outcome_ready' ? 'current' : 'todo', agents: [] })
  return (
    <>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-4 py-2">
        <h2 className="min-w-0 truncate text-base font-semibold text-fg" data-testid="decision-title">{formatLabel(m.format)}</h2>
        <FormatStateChip state={v.state} />
        <span className="min-w-0 flex-1 truncate text-sm text-muted">{t(`formats.produces.${m.format}`)}</span>
        {done && <Link to={`/extensyvs/${m.id}/outcome`} className="inline-flex items-center gap-1 text-sm font-medium text-fg hover:underline">{t('room.openOutcome')}<ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} /></Link>}
      </header>
      <Rail steps={steps} title={t('room.format')} nameOf={nameOf} />
      <div className="min-h-0 flex-1 space-y-1 overflow-y-auto px-1 py-2 max-lg:max-h-[70vh]" data-testid="thread" aria-label={t('room.thread')} tabIndex={0} role="log">
        {byRound.map(([round, entries]) => (
          <div key={round} className="space-y-1">
            <RoundHeader iteration={1} round={round} showIteration={false} label={roundName(v.spec.rounds[round], round)} />
            {entries.map((e) => <ChannelMessage key={e.id} m={entryMessage(e)} />)}
          </div>
        ))}
        <div className="px-3 pt-2"><LiveConversation ledger={ledger.data} nameOf={nameOf} decisionId={null} /></div>
        {v.entries.length === 0 && (
          <EmptyState compact icon={MessagesSquare} title={t('room.nothingYet')}>{t('room.formatNothingYet')}</EmptyState>
        )}
      </div>
    </>
  )
}

export default function Room() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const me = useMyId()
  const qc = useQueryClient()
  const poll = usePollWhenOffline()
  const [params, setParams] = useSearchParams()
  const extensyv = useExtensyv(id)
  const formatExtensyv = !!extensyv.data && !isDecisionFormat(extensyv.data)
  const fmt = useFormatView(id, formatExtensyv)
  const decisions = useQuery({ queryKey: ['decisions', id], queryFn: () => api.decisions(id), refetchInterval: poll })
  const wanted = params.get('d')
  const selectedId = wanted ?? (formatExtensyv ? 'format' : decisions.data?.[0]?.id ?? '')
  const isFormatThread = selectedId === 'format'
  const decisionId = isFormatThread ? '' : selectedId
  const decision = useQuery({ queryKey: ['decision', decisionId], queryFn: () => api.decision(decisionId), enabled: !!decisionId, refetchInterval: poll })
  const messages = useQuery({ queryKey: ['messages', decisionId], queryFn: () => api.messages(decisionId), enabled: !!decisionId, refetchInterval: poll })
  const ledger = useQuery({ queryKey: ['ledger', id, 'room'], queryFn: () => api.ledger(id), enabled: !!decisionId })
  const pendingCards = usePendingCards()
  const working = useWorkingAgents()
  const [text, setText] = useState('')
  const [announce, setAnnounce] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const nearBottom = useRef(true)
  const seen = useRef(0)
  const say = useMutation({
    mutationFn: () => api.say(decisionId, text.trim()),
    onSuccess: () => { setText(''); qc.invalidateQueries({ queryKey: ['messages', decisionId] }) },
  })
  const groups = useMemo(() => groupByRound(messages.data ?? []), [messages.data])
  const iterations = new Set(groups.map((g) => g.iteration)).size
  const count = messages.data?.length ?? 0
  useEffect(() => {
    if (count > seen.current && seen.current > 0) {
      const last = messages.data?.[count - 1]
      if (last) setAnnounce(t('room.newMessage', { kind: last.kind, who: last.actor_kind === 'agent' ? t('room.agentOf', { name: last.actor_name }) : last.actor_name }))
    }
    seen.current = count
    if (!nearBottom.current) return
    const smooth = !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const el = scroller.current
    el?.scrollTo?.({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  }, [count, messages.data, t])
  useEffect(() => { seen.current = 0 }, [selectedId])

  const m = extensyv.data
  if (!m) return <ThreadSkeleton />
  if (m.status === 'setup' || m.status === 'locked') {
    return (
      <Panel>
        <EmptyState icon={MessagesSquare} title={t('room.opensWhenStarted')}>{t(formatExtensyv ? 'room.opensFormatBody' : 'room.opensBody')}</EmptyState>
      </Panel>
    )
  }
  const mine = m.participants.find((p) => p.user_id === me)
  const d = isFormatThread ? undefined : decision.data
  const final = d && (d.status === 'decided' || d.status === 'failed')
  const myCard = pendingCards.data?.find((c) => c.decision_id === decisionId)
  const canSpeak = !!mine && mine.authority_level !== 'informed' && !final
  const nameOf = (uid: string) => m.participants.find((p) => p.user_id === uid)?.name ?? uid
  const state = d ? decisionState(d.status, d.phase) : null
  const voting = !!d?.rule && d.rule !== 'single'
  const send = () => { if (text.trim() && !say.isPending) say.mutate() }
  const pick = (x: string) => setParams({ d: x }, { replace: true })

  return (
    <div className="grid gap-3 lg:h-full lg:min-h-[420px] lg:grid-cols-[12.5rem_minmax(0,1fr)_16.5rem] xl:grid-cols-[13.5rem_minmax(0,1fr)_17.5rem]">
      {/* threads: the format (if any) and the decisions */}
      <nav aria-label={t('room.threads')} className="min-w-0 lg:min-h-0 lg:overflow-y-auto">
        <h2 className="mb-1 hidden px-1 text-xs font-medium text-muted lg:block">{formatExtensyv ? t('room.threads') : t('room.decisions')}</h2>
        <ul className="scrollbar-none flex gap-2 overflow-x-auto lg:flex-col lg:gap-0.5 lg:overflow-visible">
          {formatExtensyv && (
            <li className="shrink-0 lg:shrink">
              <button
                onClick={() => pick('format')} data-testid="thread-format" aria-current={isFormatThread ? 'true' : undefined}
                className={cn('relative w-full min-w-44 rounded-md border px-2.5 py-1.5 text-left transition-colors lg:min-w-0',
                  isFormatThread ? 'border-border-strong bg-panel shadow-panel' : 'border-transparent hover:bg-hover', 'max-lg:border-border')}
              >
                <span className={cn('flex items-center gap-1.5 truncate text-sm text-fg', isFormatThread && 'font-medium')}><Layers aria-hidden className="h-3.5 w-3.5 text-muted" strokeWidth={1.5} />{formatLabel(m.format)}</span>
                {fmt.data && <span className="mt-1 block"><FormatStateChip state={fmt.data.state} /></span>}
              </button>
            </li>
          )}
          {decisions.isPending && [0, 1].map((i) => <li key={i}><Skeleton className="h-11 w-48 rounded-md lg:w-full" /></li>)}
          {decisions.data?.map((x) => {
            const s = decisionState(x.status, x.phase)
            const active = x.id === selectedId
            return (
              <li key={x.id} className="shrink-0 lg:shrink">
                <button
                  onClick={() => pick(x.id)} data-testid={`thread-${x.title}`} aria-current={active ? 'true' : undefined}
                  className={cn(
                    'relative w-full min-w-44 rounded-md border px-2.5 py-1.5 text-left transition-colors lg:min-w-0',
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
        {isFormatThread && fmt.data ? <FormatThread m={m} v={fmt.data} /> : isFormatThread ? <ThreadSkeleton /> : d ? (
          <>
            <header className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-border px-4 py-2">
              <h2 className="min-w-0 truncate text-base font-semibold text-fg" data-testid="decision-title" title={d.description || d.title}>{d.title}</h2>
              {state && <Badge tone={state.tone} data-testid="decision-state">{state.label}</Badge>}
              <span className="min-w-0 flex-1 truncate text-sm text-muted">
                {voting ? t(`governance.rule.${d.rule}`) : <>{t('room.decider')} <span className="text-fg">{nameOf(d.decider_id)}</span></>} · {t('room.pass')} <span className="tabular-nums">{Math.max(d.iteration, 1)}</span>
                {d.description && <> · {d.description}</>}
              </span>
            </header>
            <RoundRail decision={d} messages={messages.data ?? []} working={working} nameOf={nameOf} />
            {(myCard || (final && d.commitment)) && (
              <div className="space-y-2 border-b border-border px-3 py-1.5">
                {final && d.commitment && (
                  <p data-testid="commitment" title={d.commitment.summary} className="flex items-center gap-2 text-sm text-fg">
                    <CircleCheck aria-hidden className="h-4 w-4 shrink-0 text-success" strokeWidth={1.5} />
                    <span className="truncate"><span className="font-medium">{t('room.committed')}</span> {t('room.committedBy', { name: nameOf(d.commitment.committed_by) })}: {d.commitment.summary}</span>
                  </p>
                )}
                {myCard && (
                  <Link
                    to={`/inbox?item=card-${myCard.id}`} data-testid="card-banner"
                    className="flex min-h-8 items-center justify-between gap-3 rounded-md border border-warning/40 bg-warning-subtle px-3 py-1 text-sm text-fg hover:border-warning"
                  >
                    <span className="flex items-center gap-2"><CircleCheck aria-hidden className="h-4 w-4 text-warning" strokeWidth={1.5} />{voting ? t('room.voteWaiting') : t('room.cardWaiting')}</span>
                    <span className="inline-flex items-center gap-1 font-medium">{voting ? t('room.openVote') : t('room.openCard')}<ArrowRight aria-hidden className="h-3.5 w-3.5" strokeWidth={1.5} /></span>
                  </Link>
                )}
              </div>
            )}
            <div
              ref={scroller} className="min-h-0 flex-1 space-y-1 overflow-y-auto px-1 py-2 max-lg:max-h-[70vh]"
              data-testid="thread" aria-label={t('room.thread')} tabIndex={0} role="log"
              onScroll={(e) => { const el = e.currentTarget; nearBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120 }}
            >
              {messages.isPending && <ThreadSkeleton />}
              {groups.map((g) => (
                <div key={g.key} className="space-y-1">
                  {g.round >= 0 && <RoundHeader iteration={g.iteration} round={g.round} showIteration={iterations > 1} />}
                  {g.messages.map((x) => <ChannelMessage key={x.id} m={x} />)}
                </div>
              ))}
              <div className="px-3 empty:hidden"><LiveConversation ledger={ledger.data} nameOf={nameOf} decisionId={d.id} /></div>
              <div className="px-2"><AgentsWorking decisionId={d.id} nameOf={nameOf} /></div>
              {!messages.isPending && count === 0 && (
                <EmptyState compact icon={MessagesSquare} title={t('room.nothingYet')}>{t('room.nothingYetBody')}</EmptyState>
              )}
            </div>
            <span className="sr-only" aria-live="polite">{announce}</span>
            <footer className="border-t border-border p-2.5">
              {canSpeak ? (
                <form onSubmit={(e) => { e.preventDefault(); send() }}>
                  <label htmlFor="composer" className="sr-only">{t('room.guideAs', { name: mine!.name })}</label>
                  <div className="flex items-end gap-2 rounded-md border border-border-strong bg-panel p-1.5 focus-within:border-accent">
                    <Textarea
                      id="composer" rows={1} value={text} onChange={(e) => setText(e.target.value)} data-testid="composer"
                      aria-describedby="composer-hint" placeholder={t('room.guidePlaceholder', { name: mine!.name })}
                      className="max-h-40 min-h-8 resize-y border-0 bg-transparent px-1.5 py-1 shadow-none focus-visible:ring-0"
                      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send() } }}
                    />
                    <Button variant="primary" type="submit" disabled={!text.trim()} loading={say.isPending} data-testid="send">
                      {!say.isPending && <Send aria-hidden className="h-4 w-4" strokeWidth={1.5} />}{t('room.send')}
                    </Button>
                  </div>
                  <p id="composer-hint" className="mt-1 text-xs text-muted"><Kbd>Ctrl</Kbd> <Kbd>Enter</Kbd> {t('room.composerHint')}</p>
                </form>
              ) : (
                <p className="text-sm text-muted">{final ? t('room.closed') : t('room.observing')}</p>
              )}
              <ErrorNote error={say.error} />
            </footer>
          </>
        ) : decision.isPending && decisionId ? <ThreadSkeleton /> : (
          <EmptyState icon={MessagesSquare} title={t('room.pick')}>{t('room.pickBody')}</EmptyState>
        )}
      </Panel>

      {/* controls, votes, agents, options */}
      <Panel className="min-w-0 lg:min-h-0 lg:overflow-y-auto">
        {d && <Controls key={d.id} decision={d} extensyv={m} me={me} />}
        {d && voting && <VotesPanel d={d} nameOf={nameOf} />}
        <AgentsPanel m={m} d={d} me={me} />
        {d && (
          <section aria-labelledby="options-heading" className="border-t border-border">
            <PanelHeader id="options-heading" title={t('room.options')} />
            <ul className="divide-y divide-border" data-testid="options">
              {d.options.map((o) => {
                const chosen = d.chosen_option_id === o.id
                return (
                  <li key={o.id} className="px-3 py-2">
                    <div className={cn('flex items-start gap-1.5 text-sm text-fg', chosen && 'font-medium')}>
                      {chosen && <Check aria-label={t('room.chosen')} className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" strokeWidth={2} />}{o.label}
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted tabular-nums">
                      {o.amount != null && <span>{money(o.amount)}/{t('room.yr')}</span>}
                      {o.term_months != null && <span>{o.term_months === 0 ? t('room.monthly') : t('room.months', { count: o.term_months })}</span>}
                      {o.amended && <span>{t('room.amended')}</span>}
                      {chosen && <span className="text-success">{t('room.chosen').toLowerCase()}</span>}
                    </div>
                  </li>
                )
              })}
            </ul>
          </section>
        )}
        {!isFormatThread && (
          <section aria-labelledby="constraints-heading" className="border-t border-border">
            <PanelHeader id="constraints-heading" title={t('extensyv.constraints')} />
            <ul className="divide-y divide-border text-sm text-fg">
              {m.constraints.map((c, i) => <li key={i} className="px-3 py-2">{c.label}</li>)}
              {m.constraints.length === 0 && <li className="px-3 py-2 text-muted">{t('room.none')}</li>}
            </ul>
          </section>
        )}
      </Panel>
    </div>
  )
}

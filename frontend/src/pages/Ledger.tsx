import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ChevronRight, Download, ScrollText, ShieldAlert, ShieldCheck } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { useMeenoes } from '../api/queries'
import Card from '../components/Card'
import {
  Avatar, Badge, Button, ButtonAnchor, EmptyState, ErrorState, PageHeader, Panel, Select, Skeleton, SkeletonGroup, cn,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { fullDate, num, type Tone } from '../lib/format'
import type { CardView, LedgerEvent } from '../types'

const TYPES: Record<string, { label: string; tone?: Tone }> = {
  meenoe_created: { label: 'Meenoe created' },
  participant_invited: { label: 'Invited' },
  mandate_configured: { label: 'Mandate set' },
  mandate_locked: { label: 'Mandate locked' },
  meenoe_locked: { label: 'Meenoe locked' },
  meenoe_started: { label: 'Started', tone: 'info' },
  decision_created: { label: 'Decision created' },
  iteration_started: { label: 'Deliberation began', tone: 'info' },
  iteration_completed: { label: 'Deliberation ended', tone: 'info' },
  iteration_halted: { label: 'Deliberation halted', tone: 'warning' },
  iteration_failed: { label: 'Deliberation error', tone: 'danger' },
  option_amended: { label: 'Option amended' },
  card_shown: { label: 'Card shown', tone: 'warning' },
  card_viewed: { label: 'Card seen' },
  card_response: { label: 'Card answered', tone: 'warning' },
  human_intervention: { label: 'Human guidance' },
  takeover_started: { label: 'Takeover', tone: 'warning' },
  handback: { label: 'Handed back' },
  signoff_recorded: { label: 'Sign-off', tone: 'success' },
  commit_blocked: { label: 'Commit blocked', tone: 'danger' },
  constraint_rejected: { label: 'Constraint rejected', tone: 'danger' },
  authority_denied: { label: 'Authority denied', tone: 'danger' },
  agent_frozen: { label: 'Agent frozen' },
  agent_unfrozen: { label: 'Agent unfrozen' },
  decision_made: { label: 'Decision made', tone: 'success' },
  decision_failed: { label: 'Decision failed', tone: 'danger' },
  meenoe_closed: { label: 'Meenoe closed', tone: 'success' },
}
const typeLabel = (t: string) => TYPES[t]?.label ?? t.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())
const time = (iso: string) => new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })

export function describe(e: LedgerEvent): string {
  const p = e.payload
  switch (e.event_type) {
    case 'decision_made': return `${p.decision_title}: ${p.option?.label ?? p.option_id}${p.note ? ` — “${p.note}”` : ''} (${p.via})`
    case 'decision_created': return `${p.title} · decider ${p.decider_id}`
    case 'card_shown': return `${p.card?.card_type} card: ${p.card?.summary}`
    case 'card_response': return `${p.response}${p.note ? ` — “${p.note}”` : ''}`
    case 'human_intervention': return `“${p.content}”`
    case 'signoff_recorded': return `${p.role} sign-off${p.note ? ` — ${p.note}` : ''}`
    case 'commit_blocked': return (p.violations ?? []).map((v: { reason: string }) => v.reason).join('; ')
    case 'constraint_rejected': return (p.violations ?? []).map((v: { reason: string }) => v.reason).join('; ')
    case 'authority_denied': return `${p.action}: ${p.reason}`
    case 'option_amended': return p.option?.label ?? ''
    case 'iteration_started': return `Pass ${p.iteration}`
    case 'iteration_completed': return `Pass ${p.iteration} · ${p.converged ? 'converged' : 'split'} (${Number(p.score).toFixed(2)})`
    case 'meenoe_created': return `${p.title} · ${p.participants?.length ?? 0} participants`
    case 'agent_frozen': case 'agent_unfrozen': return String(p.target ?? '')
    case 'decision_failed': return String(p.reason ?? '')
    default: return ''
  }
}

/** Rebuild a CardView from the snapshot stored in the ledger: the card exactly as the human saw it. */
function shownCard(e: LedgerEvent, answered?: LedgerEvent): CardView {
  const card = e.payload.card ?? answered?.payload.card_shown?.card
  return {
    id: e.payload.card_id ?? e.id, decision_id: e.decision_id ?? '', meenoe_id: e.meenoe_id, meenoe_title: '',
    decision_title: card.title, user_id: e.actor_id, card_type: card.card_type, status: answered ? 'answered' : 'pending',
    iteration: card.iteration, shown_at: e.created_at, viewed_at: null,
    response: answered ? 'approve' : null, response_option_id: answered?.payload.option_id ?? null,
    response_at: answered?.created_at ?? null, user_note: answered?.payload.note ?? null,
    payload: card, blockers: {}, decision_status: 'open',
  }
}

function Actor({ e }: { e: LedgerEvent }) {
  const agent = e.actor_id.startsWith('agent:')
  const uid = agent ? e.actor_id.slice('agent:'.length) : e.actor_id
  const system = e.actor_id === 'system' || !e.actor_name
  if (system) return <span className="text-sm text-muted">System</span>
  return (
    <span className="flex min-w-0 items-center gap-2">
      <Avatar name={e.actor_name} agent={agent} userId={uid} size="xs" />
      <span className="truncate text-sm text-fg">{agent ? `${e.actor_name}'s agent` : e.actor_name}</span>
    </span>
  )
}

/** The verdict on the record: does the hash chain verify, how long is it, where is its head. */
function Verdict({ meenoeId, head, count }: { meenoeId: string; head?: LedgerEvent; count: number }) {
  const verify = useQuery({ queryKey: ['ledger-verify', meenoeId, head?.hash], queryFn: () => api.verifyLedger(meenoeId), enabled: !!head })
  const v = verify.data
  return (
    <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-border bg-panel px-4 py-3 shadow-panel">
      <div role="status" aria-live="polite" data-testid="verify-result" className="flex min-w-0 flex-1 items-center gap-2.5">
        {verify.isFetching && !v ? (
          <span className="text-base text-muted">Verifying the chain…</span>
        ) : v?.ok ? (
          <>
            <ShieldCheck aria-hidden className="h-5 w-5 shrink-0 text-success" strokeWidth={1.5} />
            <span className="text-md font-semibold text-fg">Chain verified</span>
            <span className="text-sm text-muted tabular-nums">· {num(v.events)} entries{head && <> · head <code className="font-mono text-xs text-fg">{head.hash.slice(0, 4)}…</code></>}</span>
          </>
        ) : v ? (
          <>
            <ShieldAlert aria-hidden className="h-5 w-5 shrink-0 text-danger" strokeWidth={1.5} />
            <span className="text-md font-semibold text-fg">Chain broken</span>
            <span className="text-sm text-muted">at entry {v.broken_at} · it, or one before it, was altered after it was written</span>
          </>
        ) : verify.error ? (
          <span className="text-base text-danger">{(verify.error as Error).message}</span>
        ) : (
          <span className="text-base text-muted tabular-nums">{num(count)} entries</span>
        )}
      </div>
      <div className="flex gap-2">
        <Button size="sm" onClick={() => verify.refetch()} loading={verify.isFetching} disabled={!head} data-testid="verify">
          {!verify.isFetching && <ShieldCheck aria-hidden className="h-4 w-4" strokeWidth={1.5} />}Verify
        </Button>
        <ButtonAnchor size="sm" href={api.ledgerExportUrl(meenoeId)} download data-testid="export-ledger" title="Download the full chain as JSON">
          <Download aria-hidden className="h-4 w-4" strokeWidth={1.5} />Export
        </ButtonAnchor>
      </div>
    </div>
  )
}

const TH = 'sticky top-0 z-[1] h-9 border-b border-border bg-panel px-3 text-left text-xs font-medium whitespace-nowrap text-muted first:pl-4 last:pr-4'
const TD = 'cell h-row border-b border-border px-3 align-middle first:pl-4 last:pr-4'

export default function Ledger() {
  const { id } = useParams()
  const me = useMyId()
  const poll = usePollWhenOffline()
  const [params, setParams] = useSearchParams()
  const { data, isPending, error, refetch } = useQuery({ queryKey: ['ledger', id ?? 'all', me], queryFn: () => api.ledger(id), refetchInterval: poll })
  const meenoes = useMeenoes()
  const [open, setOpen] = useState<string | null>(null)
  const type = params.get('type') ?? ''
  const dec = params.get('decision') ?? ''
  useBreadcrumbs(id ? null : [{ label: 'Ledger' }])
  const rows = data ?? []
  const sorted = useMemo(() => [...rows].sort((a, b) => b.seq - a.seq), [rows])
  const events = useMemo(() => sorted.filter((e) => (!type || e.event_type === type) && (!dec || e.decision_id === dec)), [sorted, type, dec])
  const types = useMemo(() => [...new Set(rows.map((e) => e.event_type))].sort(), [rows])
  const decisionTitles = useMemo(() => {
    const t = new Map<string, string>()
    for (const e of rows) if (e.event_type === 'decision_created' && e.decision_id) t.set(e.decision_id, String(e.payload.title ?? e.decision_id))
    for (const e of rows) if (e.decision_id && !t.has(e.decision_id)) t.set(e.decision_id, e.payload.decision_title ?? e.decision_id.slice(0, 8))
    return t
  }, [rows])
  const head = sorted[0]
  const meenoeTitle = (mid: string) => meenoes.data?.find((m) => m.id === mid)?.title ?? mid.slice(0, 8)
  const setFilter = (k: string, v: string) => {
    const next = new URLSearchParams(params)
    if (v) next.set(k, v)
    else next.delete(k)
    setParams(next, { replace: true })
  }

  return (
    <div>
      {!id && (
        <PageHeader
          title="Ledger"
          meta={<span>Append-only and hash-chained: every decision, commitment and the exact card people saw{data && <> · <span className="tabular-nums">{num(rows.length)}</span> entries</>}</span>}
        />
      )}
      {id && <Verdict meenoeId={id} head={head} count={rows.length} />}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Select aria-label="Event type" value={type} onChange={(e) => setFilter('type', e.target.value)} className="w-52" data-testid="ledger-filter">
          <option value="">All event types</option>
          {types.map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}
        </Select>
        {decisionTitles.size > 0 && (
          <Select aria-label="Decision" value={dec} onChange={(e) => setFilter('decision', e.target.value)} className="w-52">
            <option value="">All decisions</option>
            {[...decisionTitles].map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
        )}
        {(type || dec) && <Button size="sm" variant="ghost" onClick={() => setParams({}, { replace: true })}>Clear filters</Button>}
        <span className="ml-auto text-sm text-muted tabular-nums">{num(events.length)} of {num(rows.length)}</span>
      </div>

      <Panel className="overflow-x-auto lg:overflow-x-visible">
        <table className="w-full border-separate border-spacing-0 text-base" data-testid="ledger-list">
          <caption className="sr-only">Ledger entries, newest first</caption>
          <thead>
            <tr>
              <th scope="col" className={cn(TH, 'w-14 text-right')}>#</th>
              <th scope="col" className={cn(TH, 'w-36 max-md:hidden')}>Time</th>
              <th scope="col" className={cn(TH, 'w-40')}>Event</th>
              <th scope="col" className={cn(TH, 'w-44 max-lg:hidden')}>Actor</th>
              <th scope="col" className={TH}>Summary</th>
              <th scope="col" className={cn(TH, 'w-24 max-sm:hidden')}>Hash</th>
              <th scope="col" className={cn(TH, 'w-10')}><span className="sr-only">Details</span></th>
            </tr>
          </thead>
          {isPending && (
            <tbody><tr><td colSpan={7}>
              <SkeletonGroup label="Loading the ledger" className="divide-y divide-border">
                {[0, 1, 2, 3, 4, 5].map((i) => (
                  <div key={i} className="flex h-row items-center gap-6 px-4">
                    <Skeleton className="h-3 w-8" /><Skeleton className="h-3 w-28" /><Skeleton className="h-4 w-24 rounded-sm" />
                    <Skeleton className="h-3 flex-1" style={{ maxWidth: `${60 - i * 6}%` }} /><Skeleton className="h-3 w-16" />
                  </div>
                ))}
              </SkeletonGroup>
            </td></tr></tbody>
          )}
          {error && !data && <tbody><tr><td colSpan={7}><ErrorState error={error} onRetry={() => refetch()} /></td></tr></tbody>}
          {data && events.length === 0 && (
            <tbody><tr><td colSpan={7}>
              {rows.length === 0
                ? <EmptyState icon={ScrollText} title="No entries yet" action={!id && <Link to="/meenoes" className="text-sm text-fg underline underline-offset-4">Open a Meenoe</Link>}>Entries appear as soon as someone acts on a Meenoe.</EmptyState>
                : <EmptyState compact icon={ScrollText} title="No entries match the filters" action={<Button size="sm" onClick={() => setParams({}, { replace: true })}>Clear filters</Button>} />}
            </td></tr></tbody>
          )}
          {events.map((e) => {
            const t = TYPES[e.event_type]
            const isOpen = open === e.id
            const answered = e.event_type === 'card_shown' ? rows.find((x) => x.event_type === 'decision_made' && x.payload.card_shown?.card_id === e.payload.card_id) : undefined
            const showCard = (e.event_type === 'card_shown' && isOpen) || (e.event_type === 'decision_made' && isOpen && e.payload.card_shown)
            const text = describe(e)
            const toggle = () => setOpen(isOpen ? null : e.id)
            return (
              <tbody key={e.id} data-testid={`ledger-${e.event_type}`}>
                <tr className={cn('cursor-pointer transition-colors hover:bg-hover', isOpen && 'bg-subtle/60')} onClick={(ev) => { if (!(ev.target as HTMLElement).closest('button,a')) toggle() }}>
                  <td className={cn(TD, 'text-right font-mono text-xs text-muted tabular-nums')}>{e.seq}</td>
                  <td className={cn(TD, 'text-sm whitespace-nowrap text-muted tabular-nums max-md:hidden')}><time dateTime={e.created_at} title={fullDate(e.created_at)}>{time(e.created_at)}</time></td>
                  <td className={TD}><Badge tone={t?.tone ?? 'neutral'}>{typeLabel(e.event_type)}</Badge></td>
                  <td className={cn(TD, 'max-lg:hidden')}><Actor e={e} /></td>
                  <td className={cn(TD, 'max-w-0')}>
                    <span className="block truncate text-sm text-fg" title={text}>
                      {!id && <span className="text-muted">{meenoeTitle(e.meenoe_id)} · </span>}
                      {text || <span className="text-muted">—</span>}
                      <span className="text-muted lg:hidden"> · {e.actor_name}</span>
                    </span>
                  </td>
                  <td className={cn(TD, 'font-mono text-xs text-muted max-sm:hidden')} title={e.hash}>{e.hash.slice(0, 8)}</td>
                  <td className={cn(TD, 'px-1 last:pr-2')}>
                    <button
                      type="button" onClick={toggle} aria-expanded={isOpen} aria-label={`${isOpen ? 'Hide' : 'Show'} entry ${e.seq}`}
                      className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted hover:bg-hover hover:text-fg pointer-coarse:h-11 pointer-coarse:w-11"
                    >
                      <ChevronRight aria-hidden className={cn('h-4 w-4 transition-transform', isOpen && 'rotate-90')} strokeWidth={1.5} />
                    </button>
                  </td>
                </tr>
                {isOpen && (
                  <tr>
                    <td colSpan={7} className="border-b border-border bg-subtle/40 px-4 py-4">
                      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
                        {showCard && (
                          <div className="min-w-0">
                            <h3 className="mb-2 text-xs font-medium text-muted">The card as it was shown</h3>
                            <Card readOnly card={e.event_type === 'card_shown' ? shownCard(e, answered) : shownCard({ ...e, payload: { ...e.payload, card: e.payload.card_shown.card, card_id: e.payload.card_shown.card_id }, created_at: e.payload.card_shown.shown_at }, e)} />
                          </div>
                        )}
                        <div className="min-w-0">
                          <dl className="mb-2 grid grid-cols-[4rem_minmax(0,1fr)] gap-x-3 gap-y-1 font-mono text-xs">
                            <dt className="text-muted">hash</dt><dd className="break-all text-fg">{e.hash}</dd>
                            <dt className="text-muted">prev</dt><dd className="break-all text-muted">{e.prev_hash}</dd>
                            <dt className="text-muted">actor</dt><dd className="break-all text-muted">{e.actor_id}</dd>
                          </dl>
                          <pre className="max-h-80 overflow-auto rounded-md border border-border bg-panel p-3 font-mono text-xs leading-5 text-fg">{JSON.stringify(e.payload, null, 2)}</pre>
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </tbody>
            )
          })}
        </table>
      </Panel>
    </div>
  )
}

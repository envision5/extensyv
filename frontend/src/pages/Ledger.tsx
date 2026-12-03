import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import i18n, { locale } from '../i18n'
import { useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ChevronRight, Download, ScrollText, ShieldAlert, ShieldCheck } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { useExtensyvs } from '../api/queries'
import Card from '../components/Card'
import {
  Avatar, Badge, Button, ButtonAnchor, EmptyState, ErrorState, PageHeader, Panel, Select, Skeleton, SkeletonGroup, Tooltip, cn,
} from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { fullDate, num, type Tone } from '../lib/format'
import type { CardView, LedgerEvent } from '../types'

const TONES: Record<string, Tone> = {
  extensyv_started: 'info', iteration_started: 'info', iteration_completed: 'info', iteration_halted: 'warning', iteration_failed: 'danger',
  card_shown: 'warning', card_response: 'warning', takeover_started: 'warning', signoff_recorded: 'success',
  commit_blocked: 'danger', constraint_rejected: 'danger', authority_denied: 'danger',
  decision_made: 'success', decision_failed: 'danger', extensyv_closed: 'success',
}
/** The label of an event type; types this build does not know yet fall back to their name in sentence case. */
const typeLabel = (t: string) => i18n.t(`ledger.event.${t}`, { defaultValue: t.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()) })
const time = (iso: string) => new Date(iso).toLocaleString(locale(), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })

/** One line about the entry, in the active language. Payload values (titles, notes, reasons) are user and agent content. */
export function describe(e: LedgerEvent): string {
  const p = e.payload
  const d = (k: string, o: Record<string, unknown> = {}) => i18n.t(`ledger.desc.${k}`, o)
  const quoted = (n?: string) => (n ? ` — “${n}”` : '')
  switch (e.event_type) {
    case 'decision_made': return `${p.decision_title}: ${p.option?.label ?? p.option_id}${quoted(p.note)} (${p.via})`
    case 'decision_created': return d('decider', { title: p.title, decider: p.decider_id })
    case 'card_shown': return d('card', { type: d(`cardType.${p.card?.card_type}`, { defaultValue: p.card?.card_type }), summary: p.card?.summary })
    case 'card_response': return `${p.response}${quoted(p.note)}`
    case 'human_intervention': return `“${p.content}”`
    case 'signoff_recorded': return `${d('signoff', { role: p.role })}${p.note ? ` — ${p.note}` : ''}`
    case 'commit_blocked': return (p.violations ?? []).map((v: { reason: string }) => v.reason).join('; ')
    case 'constraint_rejected': return (p.violations ?? []).map((v: { reason: string }) => v.reason).join('; ')
    case 'authority_denied': return `${p.action}: ${p.reason}`
    case 'option_amended': return p.option?.label ?? ''
    case 'iteration_started': return d('pass', { n: p.iteration })
    case 'iteration_completed': return d('passResult', { n: p.iteration, result: d(p.converged ? 'converged' : 'split'), score: num(Number(p.score), { minimumFractionDigits: 2, maximumFractionDigits: 2 }) })
    case 'extensyv_created': return d('participants', { title: p.title, count: p.participants?.length ?? 0 })
    case 'agent_frozen': case 'agent_unfrozen': return String(p.target ?? '')
    case 'decision_failed': return String(p.reason ?? '')
    default: return ''
  }
}

/** Rebuild a CardView from the snapshot stored in the ledger: the card exactly as the human saw it. */
function shownCard(e: LedgerEvent, answered?: LedgerEvent): CardView {
  const card = e.payload.card ?? answered?.payload.card_shown?.card
  return {
    id: e.payload.card_id ?? e.id, decision_id: e.decision_id ?? '', extensyv_id: e.extensyv_id, extensyv_title: '',
    decision_title: card.title, user_id: e.actor_id, card_type: card.card_type, status: answered ? 'answered' : 'pending',
    iteration: card.iteration, shown_at: e.created_at, viewed_at: null,
    response: answered ? 'approve' : null, response_option_id: answered?.payload.option_id ?? null,
    response_at: answered?.created_at ?? null, user_note: answered?.payload.note ?? null,
    payload: card, blockers: {}, decision_status: 'open',
  }
}

function Actor({ e }: { e: LedgerEvent }) {
  const { t } = useTranslation()
  const agent = e.actor_id.startsWith('agent:')
  const uid = agent ? e.actor_id.slice('agent:'.length) : e.actor_id
  const system = e.actor_id === 'system' || !e.actor_name
  if (system) return <span className="text-sm text-muted">{t('ledger.system')}</span>
  return (
    <span className="flex min-w-0 items-center gap-2">
      <Avatar name={e.actor_name} agent={agent} userId={uid} size="xs" />
      <span className="truncate text-sm text-fg">{agent ? t('ledger.agentOf', { name: e.actor_name }) : e.actor_name}</span>
    </span>
  )
}

/** The verdict on the record: does the hash chain verify, how long is it, where is its head. */
function Verdict({ extensyvId, head, count }: { extensyvId: string; head?: LedgerEvent; count: number }) {
  const { t } = useTranslation()
  const verify = useQuery({ queryKey: ['ledger-verify', extensyvId, head?.hash], queryFn: () => api.verifyLedger(extensyvId), enabled: !!head })
  const v = verify.data
  return (
    <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-border bg-panel px-4 py-3 shadow-panel">
      <div role="status" aria-live="polite" data-testid="verify-result" className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-0.5 max-sm:basis-full">
        {verify.isFetching && !v ? (
          <span className="text-base text-muted">{t('ledger.verifying')}</span>
        ) : v?.ok ? (
          <>
            <ShieldCheck aria-hidden className="h-5 w-5 shrink-0 text-success" strokeWidth={1.5} />
            <span className="text-md font-semibold whitespace-nowrap text-fg">{t('ledger.verified')}</span>
            <span className="text-sm text-muted tabular-nums">· {t('ledger.entries', { count: v.events })}{head && <> · {t('ledger.head')} <code className="font-mono text-xs text-fg">{head.hash.slice(0, 4)}…</code></>}</span>
          </>
        ) : v ? (
          <>
            <ShieldAlert aria-hidden className="h-5 w-5 shrink-0 text-danger" strokeWidth={1.5} />
            <span className="text-md font-semibold text-fg">{t('ledger.broken')}</span>
            <span className="text-sm text-muted">
              {v.reason && v.reason !== 'edited' ? t(`ledger.reason.${v.reason}`) : t('ledger.brokenAt', { seq: v.broken_at })}
            </span>
          </>
        ) : verify.error ? (
          <span className="text-base text-danger">{(verify.error as Error).message}</span>
        ) : (
          <span className="text-base text-muted tabular-nums">{t('ledger.entries', { count })}</span>
        )}
      </div>
      <div className="flex gap-2">
        <Button size="sm" onClick={() => verify.refetch()} loading={verify.isFetching} disabled={!head} data-testid="verify">
          {!verify.isFetching && <ShieldCheck aria-hidden className="h-4 w-4" strokeWidth={1.5} />}{t('ledger.verify')}
        </Button>
        <ButtonAnchor size="sm" href={api.ledgerExportUrl(extensyvId)} download data-testid="export-ledger" title={t('ledger.exportHint')}>
          <Download aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('ledger.export')}
        </ButtonAnchor>
      </div>
    </div>
  )
}

const TH = 'sticky top-0 z-[1] h-9 border-b border-border bg-panel px-3 text-left text-xs font-medium whitespace-nowrap text-muted first:pl-4 last:pr-4'
const TD = 'cell h-row border-b border-border px-3 align-middle first:pl-4 last:pr-4'

export default function Ledger() {
  const { t } = useTranslation()
  const { id } = useParams()
  const me = useMyId()
  const poll = usePollWhenOffline()
  const [params, setParams] = useSearchParams()
  const { data, isPending, error, refetch } = useQuery({ queryKey: ['ledger', id ?? 'all', me], queryFn: () => api.ledger(id), refetchInterval: poll })
  const extensyvs = useExtensyvs()
  const [open, setOpen] = useState<string | null>(null)
  const type = params.get('type') ?? ''
  const dec = params.get('decision') ?? ''
  useBreadcrumbs(id ? null : [{ label: t('nav.ledger') }])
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
  const extensyvTitle = (mid: string) => extensyvs.data?.find((m) => m.id === mid)?.title ?? mid.slice(0, 8)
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
          title={t('ledger.title')}
          meta={<span>{t('ledger.lead')}{data && <> · <span className="tabular-nums">{t('ledger.entries', { count: rows.length })}</span></>}</span>}
        />
      )}
      {id && <Verdict extensyvId={id} head={head} count={rows.length} />}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Select aria-label={t('ledger.eventType')} value={type} onChange={(e) => setFilter('type', e.target.value)} className="w-52" data-testid="ledger-filter">
          <option value="">{t('ledger.allTypes')}</option>
          {types.map((x) => <option key={x} value={x}>{typeLabel(x)}</option>)}
        </Select>
        {decisionTitles.size > 0 && (
          <Select aria-label={t('ledger.decision')} value={dec} onChange={(e) => setFilter('decision', e.target.value)} className="w-52">
            <option value="">{t('ledger.allDecisions')}</option>
            {[...decisionTitles].map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
        )}
        {(type || dec) && <Button size="sm" variant="ghost" onClick={() => setParams({}, { replace: true })}>{t('ledger.clearFilters')}</Button>}
        <span className="ml-auto text-sm text-muted tabular-nums">{t('ledger.shownOf', { shown: num(events.length), total: num(rows.length) })}</span>
      </div>

      <Panel className="overflow-x-auto lg:overflow-x-visible">
        <table className="w-full border-separate border-spacing-0 text-base" data-testid="ledger-list">
          <caption className="sr-only">{t('ledger.caption')}</caption>
          <thead>
            <tr>
              {/* The number is the organization-wide position, so a single Extensyv's chain shows gaps where other
                  Extensyvs wrote. Saying so on the column stops the gaps from reading as deleted events. */}
              <th scope="col" className={cn(TH, 'w-14 text-right')}>
                <Tooltip content={t('ledger.col.seqHint')}><span className="underline decoration-dotted underline-offset-4">#</span></Tooltip>
              </th>
              <th scope="col" className={cn(TH, 'w-36 max-md:hidden')}>{t('ledger.col.time')}</th>
              <th scope="col" className={cn(TH, 'w-40')}>{t('ledger.col.event')}</th>
              <th scope="col" className={cn(TH, 'w-44 max-lg:hidden')}>{t('ledger.col.actor')}</th>
              <th scope="col" className={TH}>{t('ledger.col.summary')}</th>
              <th scope="col" className={cn(TH, 'w-24 max-sm:hidden')}>{t('ledger.col.hash')}</th>
              <th scope="col" className={cn(TH, 'w-10')}><span className="sr-only">{t('ledger.col.details')}</span></th>
            </tr>
          </thead>
          {isPending && (
            <tbody><tr><td colSpan={7}>
              <SkeletonGroup label={t('ledger.loading')} className="divide-y divide-border">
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
                ? <EmptyState icon={ScrollText} title={t('ledger.emptyTitle')} action={!id && <Link to="/extensyvs" className="text-sm text-fg underline underline-offset-4">{t('ledger.openExtensyv')}</Link>}>{t('ledger.emptyBody')}</EmptyState>
                : <EmptyState compact icon={ScrollText} title={t('ledger.noMatch')} action={<Button size="sm" onClick={() => setParams({}, { replace: true })}>{t('ledger.clearFilters')}</Button>} />}
            </td></tr></tbody>
          )}
          {events.map((e) => {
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
                  <td className={TD}><Badge tone={TONES[e.event_type] ?? 'neutral'}>{typeLabel(e.event_type)}</Badge></td>
                  <td className={cn(TD, 'max-lg:hidden')}><Actor e={e} /></td>
                  <td className={cn(TD, 'max-w-0')}>
                    <span className="block truncate text-sm text-fg" title={text}>
                      {!id && <span className="text-muted">{extensyvTitle(e.extensyv_id)} · </span>}
                      {text || <span className="text-muted">—</span>}
                      <span className="text-muted lg:hidden"> · {e.actor_name}</span>
                    </span>
                  </td>
                  <td className={cn(TD, 'font-mono text-xs text-muted max-sm:hidden')} title={e.hash}>{e.hash.slice(0, 8)}</td>
                  <td className={cn(TD, 'px-1 last:pr-2')}>
                    <button
                      type="button" onClick={toggle} aria-expanded={isOpen} aria-label={t(isOpen ? 'ledger.hideEntry' : 'ledger.showEntry', { seq: e.seq })}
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
                            <h3 className="mb-2 text-xs font-medium text-muted">{t('ledger.asShown')}</h3>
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

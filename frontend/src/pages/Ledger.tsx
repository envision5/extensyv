import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { ChevronDown, Download, ShieldAlert, ShieldCheck } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import Card from '../components/Card'
import { BackLink, Button, EmptyState, ErrorNote, Eyebrow, PageHeader, Select, buttonClass, cn } from '../components/ui'
import type { CardView, LedgerEvent } from '../types'
import type { Tone } from '../lib/format'

const TYPES: Record<string, { label: string; tone?: Tone }> = {
  meenoe_created: { label: 'Meenoe created' },
  participant_invited: { label: 'Invited' },
  mandate_configured: { label: 'Mandate set' },
  mandate_locked: { label: 'Mandate locked' },
  meenoe_locked: { label: 'Meenoe locked' },
  meenoe_started: { label: 'Started' },
  decision_created: { label: 'Decision created' },
  iteration_started: { label: 'Deliberation began' },
  iteration_completed: { label: 'Deliberation ended' },
  iteration_halted: { label: 'Deliberation halted', tone: 'warn' },
  iteration_failed: { label: 'Deliberation error', tone: 'accent' },
  option_amended: { label: 'Option amended' },
  card_shown: { label: 'Card shown', tone: 'warn' },
  card_viewed: { label: 'Card seen' },
  card_response: { label: 'Card answered', tone: 'warn' },
  human_intervention: { label: 'Human guidance' },
  takeover_started: { label: 'Takeover', tone: 'warn' },
  handback: { label: 'Handed back' },
  signoff_recorded: { label: 'Sign-off', tone: 'approve' },
  commit_blocked: { label: 'Commit blocked', tone: 'accent' },
  constraint_rejected: { label: 'Constraint rejected', tone: 'accent' },
  authority_denied: { label: 'Authority denied', tone: 'accent' },
  agent_frozen: { label: 'Agent frozen' },
  agent_unfrozen: { label: 'Agent unfrozen' },
  decision_made: { label: 'Decision made', tone: 'approve' },
  decision_failed: { label: 'Decision failed', tone: 'accent' },
  meenoe_closed: { label: 'Meenoe closed', tone: 'approve' },
}
const TONE_TEXT: Record<Tone, string> = {
  neutral: 'text-muted', ink: 'text-ink', accent: 'text-accent', approve: 'text-approve', warn: 'text-warn-ink',
}
const GRID = 'grid grid-cols-[3rem_minmax(0,1fr)] gap-x-4 sm:grid-cols-[5rem_minmax(0,1fr)_6rem] sm:gap-x-6'
const time = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })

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

/** The record, set like printed minutes: numbered paragraphs, the time in the left margin, the hash in the right. */
export default function Ledger() {
  const { id } = useParams()
  const me = useMyId()
  const poll = usePollWhenOffline()
  const { data = [] } = useQuery({ queryKey: ['ledger', id ?? 'all', me], queryFn: () => api.ledger(id), refetchInterval: poll })
  const verify = useMutation({ mutationFn: (mid: string) => api.verifyLedger(mid) })
  const [type, setType] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const sorted = useMemo(() => [...data].sort((a, b) => a.seq - b.seq), [data])
  const events = useMemo(() => (type ? sorted.filter((e) => e.event_type === type) : sorted), [sorted, type])
  const types = useMemo(() => [...new Set(data.map((e) => e.event_type))].sort(), [data])
  const head = sorted[sorted.length - 1]
  const broken = verify.data && !verify.data.ok ? verify.data.broken_at : null
  const brokenEvent = broken ? sorted.find((e) => e.id === broken || String(e.seq) === String(broken)) : undefined
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        back={id ? <BackLink to={`/meenoes/${id}`}>Back to the Meenoe</BackLink> : undefined}
        eyebrow="The record"
        title="Ledger"
        lead="Append-only and hash-chained: decisions, commitments and the exact cards people saw. The Room is evidence; this is the record."
        actions={
          <>
            <div className="flex items-center gap-2">
              <label htmlFor="ledger-filter" className="text-caption text-muted">Show</label>
              <Select id="ledger-filter" value={type} onChange={(e) => setType(e.target.value)} className="!w-48">
                <option value="">All entries</option>
                {types.map((t) => <option key={t} value={t}>{TYPES[t]?.label ?? t}</option>)}
              </Select>
            </div>
            {id && (
              <>
                <Button onClick={() => verify.mutate(id)} disabled={verify.isPending} data-testid="verify">
                  <ShieldCheck aria-hidden className="h-4 w-4" strokeWidth={1.75} />Verify chain
                </Button>
                <a href={api.ledgerExportUrl(id)} download className={buttonClass('quiet')} data-testid="export-ledger"
                  title="Download the full chain as JSON">
                  <Download aria-hidden className="h-4 w-4" strokeWidth={1.75} />Export
                </a>
              </>
            )}
          </>
        }
      />

      <div aria-live="polite">
        {verify.data && (
          <div
            role="status" data-testid="verify-result"
            className={cn('mb-8 flex items-center gap-4 border-y-2 py-4', verify.data.ok ? 'border-approve' : 'border-accent')}
          >
            {verify.data.ok
              ? <ShieldCheck aria-hidden className="h-6 w-6 shrink-0 text-approve" strokeWidth={1.75} />
              : <ShieldAlert aria-hidden className="h-6 w-6 shrink-0 text-accent" strokeWidth={1.75} />}
            <p className="font-serif text-lead text-ink">
              {verify.data.ok ? (
                <>
                  Chain verified · <span className="tabular-nums">{verify.data.events}</span> entries
                  {head && <> · head <span className="font-mono text-caption text-muted">{head.hash.slice(0, 4)}…</span></>}
                </>
              ) : (
                <>
                  Chain broken at entry {brokenEvent ? <span className="tabular-nums">{brokenEvent.seq}</span> : broken}
                  <span className="text-muted"> · it, or one before it, was altered after it was written.</span>
                </>
              )}
            </p>
          </div>
        )}
        <ErrorNote error={verify.error} />
      </div>

      {events.length === 0 && <EmptyState title="No entries yet">Entries appear as soon as someone acts on a Meenoe.</EmptyState>}
      {events.length > 0 && (
        <div className={cn(GRID, 'border-b border-ink pb-2')} aria-hidden>
          <Eyebrow>Time</Eyebrow>
          <Eyebrow>Entry</Eyebrow>
          <Eyebrow className="hidden text-right sm:block">Hash</Eyebrow>
        </div>
      )}
      <ol data-testid="ledger-list">
        {events.map((e, i) => {
          const t = TYPES[e.event_type] ?? { label: e.event_type }
          const isOpen = open === e.id
          const isBroken = brokenEvent?.id === e.id
          const newDay = i === 0 || day(events[i - 1].created_at) !== day(e.created_at)
          const answered = e.event_type === 'card_shown' ? data.find((x) => x.event_type === 'decision_made' && x.payload.card_shown?.card_id === e.payload.card_id) : undefined
          const showCard = (e.event_type === 'card_shown' && isOpen) || (e.event_type === 'decision_made' && isOpen && e.payload.card_shown)
          const text = describe(e)
          return (
            <li
              key={e.id} data-testid={`ledger-${e.event_type}`}
              className={cn('border-b border-rule', isBroken && 'bg-accent-soft')}
            >
              <button
                className={cn(GRID, 'min-h-11 w-full py-4 text-left transition-colors hover:bg-sunken')}
                onClick={() => setOpen(isOpen ? null : e.id)} aria-expanded={isOpen}
              >
                <span className="text-caption text-muted tabular-nums">
                  {newDay && <span className="block text-micro font-semibold uppercase tracking-[0.06em]">{day(e.created_at)}</span>}
                  <time dateTime={e.created_at}>{time(e.created_at)}</time>
                </span>
                <span className="min-w-0 text-body text-ink">
                  <span className="mr-2 font-semibold tabular-nums">{e.seq}.</span>
                  <span className={cn('font-semibold', t.tone ? TONE_TEXT[t.tone] : 'text-ink')}>{t.label}.</span>
                  {text && <> {text}</>}
                  <span className="text-muted"> — {e.actor_name}</span>
                  {isBroken && <span className="ml-2 text-micro font-semibold uppercase tracking-[0.06em] text-accent">Broken here</span>}
                  <span className="mt-1 block font-mono text-micro text-muted sm:hidden">{e.hash.slice(0, 8)}</span>
                </span>
                <span className="hidden items-start justify-end gap-2 font-mono text-micro leading-[1.6rem] text-muted sm:flex">
                  {e.hash.slice(0, 8)}
                  <ChevronDown aria-hidden className={cn('mt-1 h-4 w-4 shrink-0 transition-transform', isOpen && 'rotate-180')} strokeWidth={1.75} />
                </span>
              </button>
              {isOpen && (
                <div className={cn(GRID, 'pb-8')}>
                  <div />
                  <div className="min-w-0 space-y-4">
                    {showCard && (
                      <div>
                        <Eyebrow className="mb-2">The card as shown</Eyebrow>
                        <Card readOnly card={e.event_type === 'card_shown' ? shownCard(e, answered) : shownCard({ ...e, payload: { ...e.payload, card: e.payload.card_shown.card, card_id: e.payload.card_shown.card_id }, created_at: e.payload.card_shown.shown_at }, e)} />
                      </div>
                    )}
                    <details className="text-caption">
                      <summary className="inline-flex min-h-11 cursor-pointer items-center text-muted hover:text-ink">
                        Raw entry · #{e.seq} · <span className="ml-1 font-mono text-micro">{e.hash.slice(0, 16)}…</span>
                      </summary>
                      <dl className="mb-2 grid grid-cols-[5rem_minmax(0,1fr)] gap-x-4 gap-y-1 font-mono text-micro text-muted">
                        <dt>hash</dt><dd className="break-all text-ink">{e.hash}</dd>
                        <dt>prev</dt><dd className="break-all">{e.prev_hash}</dd>
                      </dl>
                      <pre className="max-h-72 overflow-auto rounded-md bg-sunken p-4 text-micro text-ink">{JSON.stringify(e.payload, null, 2)}</pre>
                    </details>
                  </div>
                </div>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}

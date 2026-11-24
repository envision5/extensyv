import { useMemo, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import Card from '../components/Card'
import { Badge, Button, Empty, Select, buttonClass } from '../components/ui'
import { when } from '../lib/format'
import type { CardView, LedgerEvent } from '../types'
import type { Tone } from '../lib/format'

const TYPES: Record<string, { label: string; tone: Tone }> = {
  meenoe_created: { label: 'Meenoe created', tone: 'slate' },
  participant_invited: { label: 'Invited', tone: 'slate' },
  mandate_configured: { label: 'Mandate set', tone: 'sky' },
  mandate_locked: { label: 'Mandate locked', tone: 'sky' },
  meenoe_locked: { label: 'Meenoe locked', tone: 'sky' },
  meenoe_started: { label: 'Started', tone: 'indigo' },
  decision_created: { label: 'Decision created', tone: 'slate' },
  iteration_started: { label: 'Deliberation began', tone: 'indigo' },
  iteration_completed: { label: 'Deliberation ended', tone: 'indigo' },
  iteration_halted: { label: 'Deliberation halted', tone: 'violet' },
  iteration_failed: { label: 'Deliberation error', tone: 'red' },
  option_amended: { label: 'Option amended', tone: 'violet' },
  card_shown: { label: 'Card shown', tone: 'amber' },
  card_viewed: { label: 'Card seen', tone: 'amber' },
  card_response: { label: 'Card answered', tone: 'amber' },
  human_intervention: { label: 'Human guidance', tone: 'violet' },
  takeover_started: { label: 'Takeover', tone: 'violet' },
  handback: { label: 'Handed back', tone: 'violet' },
  signoff_recorded: { label: 'Sign-off', tone: 'green' },
  commit_blocked: { label: 'Commit blocked', tone: 'red' },
  constraint_rejected: { label: 'Constraint rejected', tone: 'red' },
  authority_denied: { label: 'Authority denied', tone: 'red' },
  agent_frozen: { label: 'Agent frozen', tone: 'violet' },
  agent_unfrozen: { label: 'Agent unfrozen', tone: 'violet' },
  decision_made: { label: 'Decision made', tone: 'green' },
  decision_failed: { label: 'Decision failed', tone: 'red' },
  meenoe_closed: { label: 'Meenoe closed', tone: 'green' },
}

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

export default function Ledger() {
  const { id } = useParams()
  const me = useMyId()
  const poll = usePollWhenOffline()
  const { data = [] } = useQuery({ queryKey: ['ledger', id ?? 'all', me], queryFn: () => api.ledger(id), refetchInterval: poll })
  const verify = useMutation({ mutationFn: (mid: string) => api.verifyLedger(mid) })
  const [type, setType] = useState('')
  const [open, setOpen] = useState<string | null>(null)

  const events = useMemo(() => {
    const list = [...data].sort((a, b) => a.seq - b.seq)
    return type ? list.filter((e) => e.event_type === type) : list
  }, [data, type])
  const types = useMemo(() => [...new Set(data.map((e) => e.event_type))].sort(), [data])
  const meenoeId = id ?? data[0]?.meenoe_id

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          {id && <Link to={`/meenoes/${id}`} className="text-sm text-indigo-600 hover:underline">← Meenoe</Link>}
          <h1 className="text-2xl font-semibold text-slate-900">Ledger</h1>
          <p className="text-sm text-slate-500">Append-only. Decisions, commitments and the exact cards humans saw. The channel is evidence; this is the record.</p>
        </div>
        <div className="flex items-center gap-2">
          <Select aria-label="Filter" value={type} onChange={(e) => setType(e.target.value)} className="!w-48">
            <option value="">All events</option>
            {types.map((t) => <option key={t} value={t}>{TYPES[t]?.label ?? t}</option>)}
          </Select>
          {id && (
            <>
              <Button onClick={() => verify.mutate(id)} disabled={verify.isPending} data-testid="verify">Verify chain</Button>
              <a href={api.ledgerExportUrl(id)} download className={buttonClass()} data-testid="export-ledger"
                title="Download the full chain as JSON">Export</a>
            </>
          )}
        </div>
      </div>
      {verify.data && (
        <div role="status" data-testid="verify-result" className={`rounded-lg px-3 py-2 text-sm ring-1 ${verify.data.ok ? 'bg-emerald-50 text-emerald-800 ring-emerald-200' : 'bg-red-50 text-red-800 ring-red-200'}`}>
          {verify.data.ok ? `Chain intact: ${verify.data.events} events, none altered.` : `Chain broken at event ${verify.data.broken_at}.`}
        </div>
      )}
      {events.length === 0 && <Empty>No events yet.</Empty>}
      <ol className="space-y-2" data-testid="ledger-list">
        {events.map((e) => {
          const t = TYPES[e.event_type] ?? { label: e.event_type, tone: 'slate' as Tone }
          const isOpen = open === e.id
          const answered = e.event_type === 'card_shown' ? data.find((x) => x.event_type === 'decision_made' && x.payload.card_shown?.card_id === e.payload.card_id) : undefined
          const showCard = (e.event_type === 'card_shown' && isOpen) || (e.event_type === 'decision_made' && isOpen && e.payload.card_shown)
          return (
            <li key={e.id} className="rounded-xl bg-white ring-1 ring-slate-200" data-testid={`ledger-${e.event_type}`}>
              <button className="flex w-full items-center gap-3 px-4 py-2.5 text-left" onClick={() => setOpen(isOpen ? null : e.id)} aria-expanded={isOpen}>
                <Badge tone={t.tone}>{t.label}</Badge>
                <span className="min-w-0 flex-1 truncate text-sm text-slate-700">{describe(e)}</span>
                <span className="hidden text-xs text-slate-400 sm:inline">{e.actor_name}</span>
                <span className="text-xs text-slate-400">{when(e.created_at)}</span>
              </button>
              {isOpen && (
                <div className="space-y-3 border-t border-slate-100 px-4 py-3">
                  {showCard && (
                    <div>
                      <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">The card as shown</div>
                      <Card readOnly card={e.event_type === 'card_shown' ? shownCard(e, answered) : shownCard({ ...e, payload: { ...e.payload, card: e.payload.card_shown.card, card_id: e.payload.card_shown.card_id }, created_at: e.payload.card_shown.shown_at }, e)} />
                    </div>
                  )}
                  <details>
                    <summary className="cursor-pointer text-xs text-slate-500">Raw event · #{e.seq} · hash {e.hash.slice(0, 12)}…</summary>
                    <pre className="mt-2 max-h-72 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{JSON.stringify(e.payload, null, 2)}</pre>
                  </details>
                </div>
              )}
            </li>
          )
        })}
      </ol>
      {!id && meenoeId && null}
    </div>
  )
}
import { useState } from 'react'
import type { CardView } from '../types'
import { money, pct, when } from '../lib/format'
import { Badge, Button, Textarea, cn } from './ui'

interface Props {
  card: CardView
  /** Respond handler. Omit (or set readOnly) to show the card exactly as it was shown, e.g. in the ledger. */
  onRespond?: (response: 'approve' | 'object' | 'takeover', optionId?: string, note?: string) => void
  busy?: boolean
  readOnly?: boolean
}

const STAKES = { low: 'green', medium: 'amber', high: 'red' } as const

/** The one-screen artifact: recommendation, the strongest fact against it, and three ways to respond. */
export default function Card({ card, onRespond, busy, readOnly }: Props) {
  const p = card.payload
  const [mode, setMode] = useState<'idle' | 'object' | 'takeover'>('idle')
  const [note, setNote] = useState('')
  const pending = card.status === 'pending' && !readOnly && !!onRespond
  const isSplit = p.card_type === 'disagreement'
  const approveActions = p.options.filter((o) => o.id === 'approve')

  const blockersFor = (optionId?: string) => (optionId ? card.blockers[optionId] ?? [] : [])
  const submit = (kind: 'object' | 'takeover') => {
    onRespond?.(kind, undefined, note.trim() || undefined)
    setMode('idle')
    setNote('')
  }

  return (
    <article data-testid="card" className="overflow-hidden rounded-2xl bg-white shadow-md ring-1 ring-slate-200">
      <header className={cn('px-5 py-4', isSplit ? 'bg-amber-50' : 'bg-indigo-50')}>
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <span>{card.meenoe_title}</span><span>·</span><span>{p.title}</span>
          {p.iteration > 1 && <Badge tone="violet">Round {p.iteration}</Badge>}
          {card.status !== 'pending' && <Badge tone="slate">{card.status}{card.response ? ` · ${card.response}` : ''}</Badge>}
        </div>
        <h3 className="mt-1 text-lg font-semibold text-slate-900" data-testid="card-summary">{p.summary}</h3>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Badge tone={isSplit ? 'amber' : 'indigo'} data-testid="card-recommendation">{p.recommendation}</Badge>
          <Badge tone="slate" title={p.convergence.reason}>Confidence {pct(p.confidence)}</Badge>
          <Badge tone={STAKES[p.stakes]}>Stakes: {p.stakes}</Badge>
          <Badge tone={p.reversible ? 'green' : 'amber'}>{p.reversible ? 'Reversible' : 'Hard to reverse'}</Badge>
          <Badge tone="slate">Decide by {when(p.deadline)}</Badge>
        </div>
      </header>

      <div className="space-y-4 px-5 py-4">
        <div className="rounded-xl bg-amber-50 p-4 ring-1 ring-amber-200" data-testid="card-objection">
          <div className="text-xs font-semibold uppercase tracking-wide text-amber-800">The strongest case against</div>
          <p className="mt-1 text-sm leading-relaxed text-amber-950">{p.strongest_objection}</p>
        </div>

        {isSplit && (
          <div className="space-y-2" data-testid="card-factions">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Where the agents split</div>
            {p.factions.map((f) => (
              <div key={f.option_id} className="rounded-lg bg-slate-50 p-3 text-sm ring-1 ring-slate-200">
                <div className="font-medium text-slate-900">{f.label}</div>
                <div className="text-xs text-slate-500">{f.agents.join(', ')}</div>
                {f.summary && <p className="mt-1 text-slate-700">{f.summary}</p>}
              </div>
            ))}
          </div>
        )}

        {p.escalations.length > 0 && (
          <ul className="space-y-1 text-sm text-slate-700" data-testid="card-escalations">
            {p.escalations.map((e) => (
              <li key={e.user_id} className="flex gap-2"><span aria-hidden>⚑</span><span>{e.note}</span></li>
            ))}
          </ul>
        )}

        {card.status === 'answered' && card.user_note && (
          <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700 ring-1 ring-slate-200">
            <span className="font-medium">Your note:</span> {card.user_note}
          </p>
        )}
      </div>

      {pending && (
        <footer className="space-y-3 border-t border-slate-100 bg-slate-50 px-5 py-4">
          {mode === 'idle' && (
            <div className="flex flex-wrap gap-2">
              {approveActions.map((a, i) => {
                const blockers = blockersFor(a.option_id)
                return (
                  <div key={`${a.option_id}-${i}`} className="flex flex-col gap-1">
                    <Button
                      variant="primary" size="lg" disabled={busy || blockers.length > 0}
                      data-testid={`card-approve-${a.option_id}`}
                      onClick={() => onRespond!('approve', a.option_id)}
                    >
                      {isSplit ? a.label : `Approve — ${a.label.replace(/^Approve /, '')}`}
                    </Button>
                    {blockers.map((b) => (
                      <span key={b} className="text-xs text-amber-700" data-testid="card-blocker">⏳ {b}</span>
                    ))}
                  </div>
                )
              })}
              <Button size="lg" disabled={busy} data-testid="card-object" onClick={() => setMode('object')}>Object</Button>
              <Button size="lg" variant="ghost" disabled={busy} data-testid="card-takeover" onClick={() => setMode('takeover')}>Take over</Button>
            </div>
          )}
          {mode !== 'idle' && (
            <div className="space-y-2">
              <label className="block text-sm font-medium text-slate-700">
                {mode === 'object' ? 'Tell your agents why. They will deliberate again.' : 'Pause the agents. Optionally leave a first message.'}
                <Textarea
                  autoFocus value={note} onChange={(e) => setNote(e.target.value)} data-testid="card-note"
                  placeholder={mode === 'object' ? 'e.g. 12 months or walk.' : 'e.g. I will talk to Acme directly.'}
                />
              </label>
              <div className="flex gap-2">
                <Button
                  variant={mode === 'object' ? 'warn' : 'primary'} disabled={busy || (mode === 'object' && !note.trim())}
                  data-testid="card-submit" onClick={() => submit(mode)}
                >
                  {mode === 'object' ? 'Send objection' : 'Take over'}
                </Button>
                <Button variant="ghost" onClick={() => { setMode('idle'); setNote('') }}>Cancel</Button>
              </div>
            </div>
          )}
        </footer>
      )}
      {!pending && card.status === 'pending' && (
        <footer className="border-t border-slate-100 bg-slate-50 px-5 py-3 text-xs text-slate-500">Shown {when(card.shown_at)}.</footer>
      )}
      {card.status === 'answered' && (
        <footer className="border-t border-slate-100 bg-slate-50 px-5 py-3 text-xs text-slate-500">
          Shown {when(card.shown_at)}{card.viewed_at ? ` · seen ${when(card.viewed_at)}` : ''} · answered {when(card.response_at)}
          {card.response === 'approve' && card.response_option_id && (
            <> · chose <span className="font-medium text-slate-700">{p.options_shown.find((o) => o.id === card.response_option_id)?.label}</span>
              {' '}({money(p.options_shown.find((o) => o.id === card.response_option_id)?.amount)})</>
          )}
        </footer>
      )}
    </article>
  )
}

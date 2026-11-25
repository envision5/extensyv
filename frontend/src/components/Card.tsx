import { useId, useState } from 'react'
import { Flag, Hourglass } from 'lucide-react'
import type { CardView } from '../types'
import { money, pct, when } from '../lib/format'
import { Badge, Button, Eyebrow, Textarea, cn } from './ui'

interface Props {
  card: CardView
  /** Respond handler. Omit (or set readOnly) to show the card exactly as it was shown, e.g. in the ledger. */
  onRespond?: (response: 'approve' | 'object' | 'takeover', optionId?: string, note?: string) => void
  busy?: boolean
  readOnly?: boolean
}

const STAKES = { low: 'Low', medium: 'Medium', high: 'High' } as const

/** One memo-line of the To / From / Re header. */
function HeadLine({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[4rem_minmax(0,1fr)] gap-x-4 py-1">
      <dt className="text-micro font-semibold uppercase tracking-[0.06em] text-muted">{k}</dt>
      <dd className="min-w-0 text-caption text-ink">{children}</dd>
    </div>
  )
}

function Fact({ k, children, title }: { k: string; children: React.ReactNode; title?: string }) {
  return (
    <div className="py-2 pr-4" title={title}>
      <dt className="text-micro font-semibold uppercase tracking-[0.06em] text-muted">{k}</dt>
      <dd className="mt-1 text-body font-medium text-ink tabular-nums">{children}</dd>
    </div>
  )
}

/** The one-page artifact, set like a memo: who it is for, the recommendation, the facts, the options, and the
 * strongest case against it in the margin where it cannot be missed. */
export default function Card({ card, onRespond, busy, readOnly }: Props) {
  const p = card.payload
  const noteId = useId()
  const [mode, setMode] = useState<'idle' | 'object' | 'takeover'>('idle')
  const [note, setNote] = useState('')
  const pending = card.status === 'pending' && !readOnly && !!onRespond
  const isSplit = p.card_type === 'disagreement'
  const approveActions = p.options.filter((o) => o.id === 'approve')
  const blockersFor = (optionId?: string) => (optionId ? card.blockers[optionId] ?? [] : [])
  const factionFor = (optionId: string) => p.factions.find((f) => f.option_id === optionId)
  const submit = (kind: 'object' | 'takeover') => {
    onRespond?.(kind, undefined, note.trim() || undefined)
    setMode('idle')
    setNote('')
  }
  const chosen = card.response_option_id ? p.options_shown.find((o) => o.id === card.response_option_id) : undefined

  return (
    <article data-testid="card" className="rounded-lg border border-rule bg-surface">
      {/* memo header */}
      <header className="px-4 pt-6 sm:px-8 sm:pt-8">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Eyebrow>
            Decision card · {isSplit ? 'The agents disagree' : 'Recommendation'}
            {p.iteration > 1 && <> · Revision {p.iteration}</>}
          </Eyebrow>
          {card.status !== 'pending' && (
            <Badge tone={card.response === 'approve' ? 'approve' : 'neutral'}>
              {card.status}{card.response ? ` · ${card.response}` : ''}
            </Badge>
          )}
        </div>
        <dl className="mt-4 border-y border-rule py-2">
          <HeadLine k="To">{readOnly ? 'The decider' : 'You, as decider'}</HeadLine>
          <HeadLine k="From">The advocate agents{card.meenoe_title ? <> · <span className="text-muted">{card.meenoe_title}</span></> : null}</HeadLine>
          <HeadLine k="Re"><span className="font-semibold">{p.title}</span></HeadLine>
          <HeadLine k="By"><span className="tabular-nums">{when(p.deadline)}</span></HeadLine>
        </dl>
      </header>

      <div className="grid gap-x-8 px-4 pt-6 pb-6 sm:px-8 sm:pb-8 lg:grid-cols-[minmax(0,1fr)_17rem]">
        {/* lead */}
        <div className="min-w-0">
          <h3 className="font-serif text-title font-medium text-ink" data-testid="card-summary">{p.summary}</h3>
          <p className="mt-4 text-lead text-ink">
            <span className="text-muted">{isSplit ? 'Status: ' : 'We recommend: '}</span>
            <strong className="font-semibold" data-testid="card-recommendation">{p.recommendation}</strong>
          </p>
          <dl className="mt-4 grid grid-cols-2 border-y border-rule sm:grid-cols-3">
            <Fact k="Confidence" title={p.convergence.reason}>{pct(p.confidence)}</Fact>
            <Fact k="Stakes">{STAKES[p.stakes]}</Fact>
            <Fact k="Reversibility">{p.reversible ? 'Reversible' : 'Hard to reverse'}</Fact>
          </dl>
        </div>

        {/* the strongest objection: a pull-quote in the right margin, directly under the lead on phones */}
        <aside
          className="mt-8 border-t-2 border-accent pt-4 lg:row-span-3 lg:mt-0 lg:self-start"
          data-testid="card-objection" aria-label="The strongest case against"
        >
          <p className="text-micro font-semibold uppercase tracking-[0.06em] text-accent">The strongest case against</p>
          <blockquote className="mt-2 font-serif text-lead leading-snug text-ink italic">
            {p.strongest_objection}
          </blockquote>
          {p.objection_severity != null && (
            <p className="mt-2 text-caption text-muted tabular-nums">Severity {pct(p.objection_severity)}</p>
          )}
        </aside>

        {/* options */}
        <div className="min-w-0">
          {p.options_shown.length > 0 && (
            <div className="mt-8 overflow-x-auto">
              <table className="w-full border-collapse text-body">
                <caption className="sr-only">Options on the table</caption>
                <thead className="border-b border-ink text-left">
                  <tr>
                    <th scope="col" className="pb-2 pr-4 text-micro font-semibold uppercase tracking-[0.06em] text-muted">Option</th>
                    <th scope="col" className="pb-2 pr-4 text-right whitespace-nowrap text-micro font-semibold uppercase tracking-[0.06em] text-muted">Per year</th>
                    <th scope="col" className="pb-2 text-right whitespace-nowrap text-micro font-semibold uppercase tracking-[0.06em] text-muted">Term</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule">
                  {p.options_shown.map((o) => {
                    const rec = !isSplit && o.id === p.recommended_option_id
                    const faction = isSplit ? factionFor(o.id) : undefined
                    return (
                      <tr key={o.id} className="align-top">
                        <td className="py-2 pr-4">
                          <span className={cn(rec && 'font-semibold')}>{o.label}</span>
                          {rec && <span className="ml-2 text-micro font-semibold uppercase tracking-[0.06em] text-approve">Recommended</span>}
                          {o.amended && <span className="ml-2 text-micro font-semibold uppercase tracking-[0.06em] text-muted">Amended</span>}
                          {faction && <span className="block text-caption text-muted">Backed by {faction.agents.join(', ')}</span>}
                        </td>
                        <td className="py-2 pr-4 text-right tabular-nums whitespace-nowrap">{money(o.amount)}</td>
                        <td className="py-2 text-right tabular-nums whitespace-nowrap">{o.term_months != null ? (o.term_months === 0 ? 'Monthly' : `${o.term_months} mo`) : '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}

          {isSplit && (
            <section className="mt-8" data-testid="card-factions" aria-label="Where the agents split">
              <Eyebrow>Where the agents split</Eyebrow>
              <ol className="mt-2 divide-y divide-rule border-y border-rule">
                {p.factions.map((f) => (
                  <li key={f.option_id} className="py-2">
                    <div className="font-semibold text-ink">{f.label}</div>
                    <div className="text-caption text-muted">{f.agents.join(', ')}</div>
                    {f.summary && <p className="mt-1 text-body text-ink">{f.summary}</p>}
                  </li>
                ))}
              </ol>
            </section>
          )}

          {p.escalations.length > 0 && (
            <ul className="mt-6 space-y-2 text-body text-ink" data-testid="card-escalations">
              {p.escalations.map((e) => (
                <li key={e.user_id} className="flex gap-2">
                  <Flag aria-hidden className="mt-1 h-4 w-4 shrink-0 text-warn" strokeWidth={1.75} />
                  <span>{e.note}</span>
                </li>
              ))}
            </ul>
          )}

          {card.status === 'answered' && card.user_note && (
            <p className="mt-6 border-t border-rule pt-4 text-body text-ink">
              <span className="font-semibold">Your note:</span> {card.user_note}
            </p>
          )}
        </div>
      </div>

      {pending && (
        <footer className="border-t border-rule px-4 py-6 sm:px-8">
          {mode === 'idle' && (
            <div className="flex flex-wrap items-start gap-4">
              {approveActions.map((a, i) => {
                const blockers = blockersFor(a.option_id)
                return (
                  <div key={`${a.option_id}-${i}`} className="flex max-w-full flex-col gap-2">
                    <Button
                      variant="approve" size="lg" disabled={busy || blockers.length > 0}
                      data-testid={`card-approve-${a.option_id}`}
                      aria-describedby={blockers.length ? `${noteId}-block-${i}` : undefined}
                      onClick={() => onRespond!('approve', a.option_id)}
                    >
                      {isSplit ? a.label : `Approve — ${a.label.replace(/^Approve /, '')}`}
                    </Button>
                    {blockers.length > 0 && (
                      <ul id={`${noteId}-block-${i}`} className="space-y-1">
                        {blockers.map((b) => (
                          <li key={b} className="flex items-start gap-2 text-caption text-warn-ink" data-testid="card-blocker">
                            <Hourglass aria-hidden className="mt-[2px] h-4 w-4 shrink-0" strokeWidth={1.75} />
                            <span>{b}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )
              })}
              <Button size="lg" disabled={busy} data-testid="card-object" onClick={() => setMode('object')}>Object</Button>
              <Button size="lg" variant="quiet" disabled={busy} data-testid="card-takeover" onClick={() => setMode('takeover')}>Take over</Button>
            </div>
          )}
          {mode !== 'idle' && (
            <div className="max-w-[60ch] space-y-4">
              <div>
                <label htmlFor={noteId} className="mb-1 block text-body font-semibold text-ink">
                  {mode === 'object' ? 'Tell your agents why. They will deliberate again.' : 'Pause the agents. Optionally leave a first message.'}
                </label>
                <Textarea
                  id={noteId} autoFocus value={note} onChange={(e) => setNote(e.target.value)} data-testid="card-note"
                  placeholder={mode === 'object' ? 'e.g. 12 months or walk.' : 'e.g. I will talk to Acme directly.'}
                />
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="primary" disabled={busy || (mode === 'object' && !note.trim())}
                  data-testid="card-submit" onClick={() => submit(mode)}
                >
                  {mode === 'object' ? 'Send objection' : 'Take over'}
                </Button>
                <Button variant="quiet" onClick={() => { setMode('idle'); setNote('') }}>Cancel</Button>
              </div>
            </div>
          )}
        </footer>
      )}
      {!pending && card.status === 'pending' && (
        <footer className="border-t border-rule px-4 py-4 text-caption text-muted sm:px-8">Shown {when(card.shown_at)}.</footer>
      )}
      {card.status === 'answered' && (
        <footer className="border-t border-rule px-4 py-4 text-caption text-muted tabular-nums sm:px-8">
          Shown {when(card.shown_at)}{card.viewed_at ? ` · seen ${when(card.viewed_at)}` : ''} · answered {when(card.response_at)}
          {card.response === 'approve' && chosen && (
            <> · chose <span className="font-semibold text-ink">{chosen.label}</span> ({money(chosen.amount)})</>
          )}
        </footer>
      )}
    </article>
  )
}

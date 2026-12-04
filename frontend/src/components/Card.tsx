import { useId, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, Flag, Hand, Hourglass, MessageSquareQuote, MessagesSquare, TriangleAlert, Users } from 'lucide-react'
import type { CardPayload, CardView } from '../types'
import { fullDate, money, pct, when } from '../lib/format'
import { Badge, Button, Kbd, Textarea, cn } from './ui'
import { Assurance, LiveRequest } from './CardProof'
import AskClerk from './AskClerk'
import OptionsMenu from './OptionsMenu'

interface Props {
  card: CardView
  /** Respond handler. Omit (or set readOnly) to show the card exactly as it was shown, e.g. in the ledger. */
  onRespond?: (response: 'approve' | 'object' | 'takeover', optionId?: string, note?: string) => void
  busy?: boolean
  readOnly?: boolean
  /** show the single-key hints (the Inbox binds a / o / t) */
  shortcuts?: boolean
  /** who the memo is addressed to */
  to?: string
  /** replaces the response toolbar (vote cards answer with the vote panel) */
  actions?: ReactNode
  /** show what was checked for this card, with a button that verifies the record (needs a signed-in session) */
  assurance?: boolean
  /** let the person ask for a live conversation instead of answering (needs a signed-in session) */
  live?: boolean
  /** let the person ask the clerk about the record before answering (needs a signed-in session) */
  ask?: boolean
}

/** One line of the To / From / Re header, labels set like small caps. */
function HeadLine({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[3.25rem_minmax(0,1fr)] items-baseline gap-x-3 py-[3px]">
      <dt className="text-[11px] font-medium tracking-[0.09em] text-faint uppercase">{k}</dt>
      <dd className="min-w-0 truncate text-sm text-fg">{children}</dd>
    </div>
  )
}

/** What the agents' positions rested on. The agreement figure is how alike their rankings are, so it says nothing
 *  about whether a person stated a position: this line does. Cards made before the basis was recorded say so. */
function Basis({ basis }: { basis: CardPayload['basis'] }) {
  const { t } = useTranslation()
  const note = <span className="block text-xs text-faint">{t('card.agreementNote')}</span>
  if (!basis) return <p data-testid="card-basis" className="mt-2 text-sm text-muted">{t('card.basis.unrecorded')}{note}</p>
  const names = (state: string) => basis.people.filter((x) => x.state === state).map((x) => x.name).join(', ')
  const none = names('default'), empty = names('empty')
  return (
    <div data-testid="card-basis" data-all-written={basis.all_written ? 'true' : 'false'} className="mt-2 text-sm">
      <p className={cn('flex items-start gap-1.5', basis.all_written ? 'text-muted' : 'text-fg')}>
        {!basis.all_written && <TriangleAlert aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />}
        <span>
          {basis.all_written ? t('card.basis.all', { total: basis.total }) : t('card.basis.some', { written: basis.written, total: basis.total })}
          {none && <> {t('card.basis.default', { names: none })}</>}
          {empty && <> {t('card.basis.empty', { names: empty })}</>}
        </span>
      </p>
      {note}
    </div>
  )
}
function Fact({ k, children, title }: { k: string; children: ReactNode; title?: string }) {
  return (
    <div className="min-w-0" title={title}>
      <dt className="text-xs text-muted">{k}</dt>
      <dd className="mt-0.5 text-base font-medium text-fg tabular-nums">{children}</dd>
    </div>
  )
}

/** The decision card, set as a memo: who it is for, the recommendation as the lead, the options as a tight table,
 * and the strongest case against it in the margin, ruled in vermilion, where it cannot be missed. */
export default function Card({ card, onRespond, busy, readOnly, shortcuts, to, actions, assurance, live, ask }: Props) {
  const { t } = useTranslation()
  const p = card.payload
  const noteId = useId()
  const [mode, setMode] = useState<'idle' | 'object' | 'takeover'>('idle')
  const [note, setNote] = useState('')
  const [asking, setAsking] = useState(false)
  const pending = card.status === 'pending' && !readOnly && !!onRespond && !actions
  const isSplit = p.card_type === 'disagreement'
  // the recommended option leads. With more than two, only the first two are buttons; the rest are in the drop-down.
  const approveActions = p.options.filter((o) => o.id === 'approve')
    .sort((a, b) => Number(!isSplit && b.option_id === p.recommended_option_id) - Number(!isSplit && a.option_id === p.recommended_option_id))
  const many = approveActions.length > 2
  // A recommendation leads with one button -- the option the agents converged on -- and keeps the alternatives in
  // the drop-down, so disagreeing with the room costs one click without the room's answer losing its place. A
  // split has no answer to protect, so its factions sit side by side.
  const shownActions = isSplit ? (many ? approveActions.slice(0, 2) : approveActions) : approveActions.slice(0, 1)
  const multi = shownActions.length > 1
  const approveLabel = (a: { label: string }) => (isSplit ? a.label : t('card.approve', { label: a.label.replace(/^Approve /, '') }))
  const blockersFor = (optionId?: string) => (optionId ? card.blockers[optionId] ?? [] : [])
  const factionFor = (optionId: string) => p.factions.find((f) => f.option_id === optionId)
  const submit = (kind: 'object' | 'takeover') => {
    onRespond?.(kind, undefined, note.trim() || undefined)
    setMode('idle')
    setNote('')
  }
  const chosen = card.response_option_id ? p.options_shown.find((o) => o.id === card.response_option_id) : undefined

  return (
    <article data-testid="card" className="@container rounded-lg border border-border bg-panel shadow-panel">
      {/* memo header */}
      <header className="px-5 pt-4 @xl:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs font-medium text-muted">
            {t('card.kind')} · {isSplit ? t('card.disagree') : t('card.recommendation')}
            {p.iteration > 1 && <> · {t('card.revision', { n: p.iteration })}</>}
          </p>
          {card.status !== 'pending'
            ? <Badge tone={card.response === 'approve' ? 'success' : 'neutral'}>{card.response ? t(`card.response.${card.response}`) : t(`card.status.${card.status}`)}</Badge>
            : !readOnly && <Badge tone="warning" icon={Hourglass}>{t('card.awaiting')}</Badge>}
        </div>
        <dl className="mt-3 border-y border-border py-1.5">
          <HeadLine k={t('card.to')}>{to ?? (readOnly ? t('card.toDecider') : p.vote ? t('card.toVoter') : t('card.toYou'))}</HeadLine>
          <HeadLine k={t('card.from')}>
            {t('card.fromAgents')}{card.extensyv_title ? <span className="text-muted"> · {card.extensyv_title}</span> : null}
          </HeadLine>
          <HeadLine k={t('card.re')}><span className="font-medium">{p.title}</span></HeadLine>
          <HeadLine k={t('card.due')}><time dateTime={p.deadline} title={fullDate(p.deadline)} className="tabular-nums">{when(p.deadline)}</time></HeadLine>
        </dl>
      </header>

      <div className="grid gap-x-8 px-5 pt-4 pb-5 @xl:px-6 @2xl:grid-cols-[minmax(0,1fr)_15rem]">
        {/* lead */}
        <div className="min-w-0">
          <h3 className="font-serif text-[22px] leading-[1.25] font-medium tracking-[-0.005em] text-fg" data-testid="card-summary">{p.summary}</h3>
          <p className="mt-3 text-md text-fg">
            {isSplit ? (
              <strong className="font-semibold" data-testid="card-no-consensus">{t(`card.noConsensus.${p.no_consensus ?? 'split'}`)}</strong>
            ) : (
              <>
                <span className="text-muted">{t('card.recommendLead')}</span>
                <strong className="font-semibold" data-testid="card-recommendation">{p.recommendation}</strong>
              </>
            )}
          </p>
          <dl className="mt-4 grid grid-cols-3 gap-4 rounded-md border border-border px-3 py-2.5">
            <Fact k={t('card.agreement')} title={p.convergence.reason}>{pct(p.convergence.score)}</Fact>
            <Fact k={t('card.stakes')}>{t(`card.stakesLevel.${p.stakes}`)}</Fact>
            <Fact k={t('card.reversibility')}>{p.reversible ? t('card.reversible') : t('card.hardToReverse')}</Fact>
          </dl>
          <Basis basis={p.basis} />
        </div>

        {/* the strongest objection: in the right margin on wide cards, directly under the lead on narrow ones */}
        <aside
          className="mt-5 border-t-2 border-accent pt-3 @2xl:row-span-3 @2xl:mt-0 @2xl:self-start @2xl:border-t-0 @2xl:border-l-2 @2xl:pt-0.5 @2xl:pl-4"
          data-testid="card-objection" aria-label={t('card.objection')}
        >
          <p className="flex items-center gap-1.5 text-[11px] font-semibold tracking-[0.09em] text-accent uppercase">
            <MessageSquareQuote aria-hidden className="h-3.5 w-3.5" strokeWidth={1.75} />{t('card.objection')}
          </p>
          <blockquote className="mt-2 text-base leading-6 text-fg">{p.strongest_objection}</blockquote>
          {p.objection_severity != null && (
            <p className="mt-2 text-xs text-muted tabular-nums">{t('card.severity', { pct: pct(p.objection_severity) })}</p>
          )}
        </aside>

        {/* options and the rest of the case */}
        <div className="min-w-0">
          {p.options_shown.length > 0 && (
            <div className="mt-5 overflow-x-auto">
              <table className="w-full border-collapse text-sm">
                <caption className="sr-only">{t('card.optionsCaption')}</caption>
                <thead>
                  <tr className="border-b border-border-strong text-left">
                    <th scope="col" className="pb-1.5 pr-3 text-xs font-medium text-muted">{t('card.option')}</th>
                    <th scope="col" className="pb-1.5 pr-3 text-right text-xs font-medium whitespace-nowrap text-muted">{t('card.perYear')}</th>
                    <th scope="col" className="pb-1.5 text-right text-xs font-medium whitespace-nowrap text-muted">{t('card.term')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {p.options_shown.map((o) => {
                    const rec = !isSplit && o.id === p.recommended_option_id
                    const faction = isSplit ? factionFor(o.id) : undefined
                    return (
                      <tr key={o.id} className={cn('align-top', rec && 'bg-subtle')}>
                        <td className="py-1.5 pr-3 pl-1">
                          <span className="flex items-start gap-1.5">
                            {rec
                              ? <Check aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-fg" strokeWidth={2.25} />
                              : <span aria-hidden className="w-3.5 shrink-0" />}
                            <span className="min-w-0">
                              <span className={cn('text-fg', rec && 'font-medium')}>{o.label}</span>
                              {rec && <span className="ml-1.5 text-xs font-medium text-muted">{t('card.recommended')}</span>}
                              {o.amended && <span className="ml-1.5 text-xs text-muted">{t('card.amended')}</span>}
                              {faction && <span className="flex items-center gap-1 text-xs text-muted"><Users aria-hidden className="h-3 w-3" strokeWidth={1.5} />{faction.agents.join(', ')}</span>}
                            </span>
                          </span>
                        </td>
                        <td className="py-1.5 pr-3 text-right whitespace-nowrap text-fg tabular-nums">{money(o.amount)}</td>
                        <td className="py-1.5 pr-1 text-right whitespace-nowrap text-fg tabular-nums">{o.term_months != null ? (o.term_months === 0 ? t('card.monthly') : t('card.months', { count: o.term_months })) : '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}

          {isSplit && (
            <section className="mt-5" data-testid="card-factions" aria-label={t('card.split')}>
              <h4 className="text-xs font-medium text-muted">{t('card.split')}</h4>
              <ol className="mt-1.5 divide-y divide-border border-y border-border">
                {p.factions.map((f) => (
                  <li key={f.option_id} className="py-2">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                      <span className="text-sm font-medium text-fg">{f.label}</span>
                      <span className="text-xs text-muted">{f.agents.join(', ')}</span>
                    </div>
                    {f.summary && <p className="mt-0.5 text-sm text-muted">{f.summary}</p>}
                  </li>
                ))}
              </ol>
            </section>
          )}

          {p.escalations.length > 0 && (
            <ul className="mt-4 space-y-1.5 text-sm text-fg" data-testid="card-escalations">
              {p.escalations.map((e) => (
                <li key={e.user_id} className="flex gap-2">
                  <Flag aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />
                  <span>{e.note}</span>
                </li>
              ))}
            </ul>
          )}

          {card.status === 'answered' && card.user_note && (
            <p className="mt-4 rounded-md bg-subtle px-3 py-2 text-sm text-fg">
              <span className="font-medium">{t('card.yourNote')}</span> {card.user_note}
            </p>
          )}
        </div>
      </div>

      {assurance && card.extensyv_id && <Assurance extensyvId={card.extensyv_id} />}
      {actions}
      {pending && (
        <footer className="rounded-b-lg border-t border-border bg-subtle/50">
          {/* the response bar stays pinned to the top of the scrolling pane once you have scrolled past it, so with a long
              clerk conversation below, the options are still one click away. The outer layer is opaque so text does not
              show through the tinted bar. */}
          <div className={cn('sticky top-0 z-20 bg-panel', asking && 'border-b border-border')}>
          <div className="bg-subtle/50 px-5 py-2.5 @xl:px-6">
            {mode === 'idle' && (
              <div className="flex flex-wrap items-start gap-2" role="toolbar" aria-label={t('card.respond')}>
                {/* several options: a row of equal columns, each label free to wrap onto a second line so that the
                    amounts that tell them apart are never cut off; one option: it sits in the row with the rest */}
                <div className={cn(multi ? 'grid w-full grid-cols-[repeat(auto-fit,minmax(min(100%,17rem),1fr))] gap-2' : 'contents')}>
                {shownActions.map((a, i) => {
                  const blockers = blockersFor(a.option_id)
                  return (
                    <div key={`${a.option_id}-${i}`} className="flex min-w-0 max-w-full flex-col gap-1.5">
                      <Button
                        variant="primary" disabled={busy || blockers.length > 0}
                        className={cn(multi && 'h-auto! min-h-8 w-full justify-start py-1.5 text-left whitespace-normal!')}
                        data-testid={`card-approve-${a.option_id}`}
                        aria-describedby={blockers.length ? `${noteId}-block-${i}` : undefined}
                        aria-keyshortcuts={shortcuts && approveActions.length === 1 ? 'a' : undefined}
                        onClick={() => onRespond!('approve', a.option_id)}
                      >
                        <Check aria-hidden className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                        {approveLabel(a)}
                        {shortcuts && approveActions.length === 1 && <Kbd className="ml-1 border-on-accent/30 bg-transparent text-on-accent/80">A</Kbd>}
                      </Button>
                      {blockers.length > 0 && (
                        <ul id={`${noteId}-block-${i}`} className="space-y-1">
                          {blockers.map((b) => (
                            <li key={b} className="flex items-start gap-1.5 text-sm text-fg" data-testid="card-blocker">
                              <Hourglass aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />
                              <span>{b}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )
                })}
                </div>
                {approveActions.length > shownActions.length && (
                  <OptionsMenu
                    disabled={busy} onPick={(id) => onRespond!('approve', id)}
                    options={approveActions.map((a) => ({
                      optionId: a.option_id, label: approveLabel(a), blockers: blockersFor(a.option_id),
                      recommended: !isSplit && a.option_id === p.recommended_option_id,
                    }))}
                  />
                )}
                <Button disabled={busy} data-testid="card-object" onClick={() => setMode('object')} aria-keyshortcuts={shortcuts ? 'o' : undefined}>
                  {t('card.object')}{shortcuts && <Kbd className="ml-1">O</Kbd>}
                </Button>
                <Button variant="ghost" disabled={busy} data-testid="card-takeover" onClick={() => setMode('takeover')} aria-keyshortcuts={shortcuts ? 't' : undefined}>
                  <Hand aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('card.takeover')}{shortcuts && <Kbd className="ml-1">T</Kbd>}
                </Button>
                {ask && (
                  <Button
                    variant="secondary" className="ml-auto" disabled={busy} data-testid="card-ask" aria-expanded={asking}
                    aria-controls={asking ? `${noteId}-ask` : undefined}
                    onClick={() => setAsking((v) => !v)}
                  >
                    <MessagesSquare aria-hidden className="h-4 w-4" strokeWidth={1.5} />
                    {asking ? t('inquiry.hide') : t('inquiry.open')}
                  </Button>
                )}
              </div>
            )}
            {mode !== 'idle' && (
              <div className="max-w-[60ch] space-y-3">
                <div>
                  <label htmlFor={noteId} className="mb-1.5 block text-sm font-medium text-fg">
                    {mode === 'object' ? t('card.objectPrompt') : t('card.takeoverPrompt')}
                  </label>
                  <Textarea
                    id={noteId} autoFocus value={note} onChange={(e) => setNote(e.target.value)} data-testid="card-note"
                    placeholder={mode === 'object' ? t('card.objectPlaceholder') : t('card.takeoverPlaceholder')}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') { e.preventDefault(); setMode('idle'); setNote('') }
                      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && (mode !== 'object' || note.trim())) { e.preventDefault(); submit(mode) }
                    }}
                  />
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="primary" disabled={busy || (mode === 'object' && !note.trim())}
                    data-testid="card-submit" onClick={() => submit(mode)}
                  >
                    {mode === 'object' ? t('card.sendObjection') : t('card.takeover')}
                  </Button>
                  <Button variant="ghost" onClick={() => { setMode('idle'); setNote('') }}>{t('common.cancel')}</Button>
                  <span className="ml-auto hidden text-xs text-muted sm:inline"><Kbd>Ctrl</Kbd> <Kbd>Enter</Kbd> {t('card.sends')} · <Kbd>Esc</Kbd> {t('card.cancels')}</span>
                </div>
              </div>
            )}
          </div>
          </div>
          {live && mode === 'idle' && (
            <div className="-mt-3 px-5 pb-3 @xl:px-6"><LiveRequest extensyvId={card.extensyv_id} decisionId={card.decision_id} disabled={busy} /></div>
          )}
          {ask && (
            <div id={`${noteId}-ask`}>
              <AskClerk card={card} open={asking} onClose={() => setAsking(false)} />
            </div>
          )}
        </footer>
      )}
      {!pending && !actions && card.status === 'pending' && (
        <footer className="border-t border-border px-5 py-2.5 text-xs text-muted @xl:px-6">{t('card.shown', { when: when(card.shown_at) })}</footer>
      )}
      {card.status === 'answered' && (
        <footer className="border-t border-border px-5 py-2.5 text-xs text-muted tabular-nums @xl:px-6">
          {t('card.shown', { when: when(card.shown_at) })}{card.viewed_at ? ` · ${t('card.seen', { when: when(card.viewed_at) })}` : ''} · {t('card.answeredAt', { when: when(card.response_at) })}
          {card.response === 'approve' && chosen && (
            <> · {t('card.chose')} <span className="font-medium text-fg">{chosen.label}</span> ({money(chosen.amount)})</>
          )}
        </footer>
      )}
    </article>
  )
}

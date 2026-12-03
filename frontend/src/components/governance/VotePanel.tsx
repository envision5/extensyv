import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Bot, Check, Hourglass } from 'lucide-react'
import { api } from '../../api/client'
import { pct } from '../../lib/format'
import type { CardView, VoteChoice } from '../../types'
import { Badge, Button, ErrorNote, Textarea, cn, useToast } from '../ui'
import TallyBar from './TallyBar'

type Pick = { choice: VoteChoice; option_id: string | null }
const same = (a: Pick | null, b: Pick | null) => !!a && !!b && a.choice === b.choice && a.option_id === b.option_id

/** Voting on a governance card: approve one option, vote against, or abstain, with a note. Under consent an objection
 * needs a reason. Your own agent's recommendation is shown with its reason; only people vote. */
export default function VotePanel({ card }: { card: CardView }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const noteId = useId()
  const p = card.payload
  const rule = card.rule ?? p.rule ?? 'majority'
  const consent = rule === 'consent'
  const tally = card.tally
  const labels = Object.fromEntries(p.options_shown.map((o) => [o.id, o.label]))
  const mine: Pick | null = card.my_vote ? { choice: card.my_vote.choice, option_id: card.my_vote.option_id } : null
  const rec = p.agent_recommendation
  const recPick: Pick | null = rec ? { choice: rec.choice, option_id: rec.option_id } : null
  const [pick, setPick] = useState<Pick | null>(mine ?? recPick)
  const [note, setNote] = useState(card.my_vote?.note ?? '')
  const waiting = tally?.status === 'waiting_notice'
  const closed = tally?.status === 'passed' || tally?.status === 'failed' || card.status !== 'pending'
  const proposal = p.proposal_option_id ?? p.recommended_option_id
  const needsReason = consent && pick?.choice === 'reject'
  const vote = useMutation({
    mutationFn: () => api.vote(card.decision_id, pick!.choice, pick!.option_id, note.trim()),
    onSuccess: () => toast(t('governance.vote.recorded'), 'success'),
    onSettled: () => {
      for (const k of ['cards', 'votes', 'decision', 'decisions', 'extensyv']) qc.invalidateQueries({ queryKey: [k] })
    },
  })
  const choices: (Pick & { label: string; testid: string })[] = consent
    ? [
      { choice: 'approve', option_id: proposal ?? null, label: t('governance.vote.consentTo', { label: labels[proposal ?? ''] ?? proposal }), testid: 'vote-approve' },
      { choice: 'reject', option_id: null, label: t('governance.vote.object'), testid: 'vote-reject' },
      { choice: 'abstain', option_id: null, label: t('governance.vote.abstain'), testid: 'vote-abstain' },
    ]
    : [
      ...p.options_shown.map((o) => ({ choice: 'approve' as const, option_id: o.id, label: t('governance.vote.for', { label: o.label }), testid: `vote-approve-${o.id}` })),
      { choice: 'reject', option_id: null, label: t('governance.vote.againstAll'), testid: 'vote-reject' },
      { choice: 'abstain', option_id: null, label: t('governance.vote.abstain'), testid: 'vote-abstain' },
    ]
  const recLabel = rec
    ? rec.choice === 'approve'
      ? (consent ? t('governance.vote.consentTo', { label: rec.label ?? '' }) : t('governance.vote.for', { label: rec.label ?? '' }))
      : rec.choice === 'reject' ? (consent ? t('governance.vote.object') : t('governance.vote.againstAll')) : t('governance.vote.abstain')
    : ''
  return (
    <section className="rounded-b-lg border-t border-border bg-subtle/50 px-5 py-4" aria-labelledby={`${noteId}-h`} data-testid="vote-panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 id={`${noteId}-h`} className="text-base font-semibold text-fg">{t(`governance.rule.${rule}`)}</h3>
        {mine && <Badge tone="success" icon={Check} data-testid="my-vote">{t('governance.vote.youVoted', { label: choices.find((c) => same(c, mine))?.label ?? mine.choice })}</Badge>}
      </div>
      {tally && <TallyBar tally={tally} labels={labels} className="mt-3" />}

      {rec && (
        <div className="mt-4 flex gap-3 rounded-md border border-border bg-panel px-3 py-2.5" data-testid="agent-recommendation">
          <Bot aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} />
          <div className="min-w-0 text-sm">
            <p className="text-fg"><span className="text-muted">{t('governance.vote.agentRecommends')}</span> <span className="font-medium">{recLabel}</span> <span className="text-muted tabular-nums">· {t('governance.vote.confidence', { pct: pct(rec.confidence) })}</span></p>
            {(rec.reason || rec.position) && <p className="mt-0.5 line-clamp-3 text-muted">{rec.reason ?? rec.position}</p>}
            <p className="mt-0.5 text-xs text-faint">{t('governance.vote.advisory')}</p>
          </div>
        </div>
      )}

      {!closed && (
        <form className="mt-4 space-y-3" onSubmit={(e) => { e.preventDefault(); if (pick && !(needsReason && !note.trim())) vote.mutate() }}>
          <fieldset disabled={waiting || vote.isPending}>
            <legend className="sr-only">{t('governance.vote.yourVote')}</legend>
            <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={t('governance.vote.yourVote')}>
              {choices.map((c) => {
                const on = same(c, pick)
                return (
                  <button
                    key={c.testid} type="button" role="radio" aria-checked={on} data-testid={c.testid} onClick={() => setPick(c)}
                    className={cn(
                      'inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-md border px-3 py-1 text-left text-base transition-colors pointer-coarse:min-h-11',
                      on ? 'border-fg bg-panel font-medium text-fg shadow-panel' : 'border-border-strong bg-panel text-fg hover:bg-hover',
                      'disabled:opacity-50',
                    )}
                  >
                    <span aria-hidden className={cn('inline-flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full border', on ? 'border-fg bg-fg' : 'border-border-strong')}>
                      {on && <span className="h-1.5 w-1.5 rounded-full bg-panel" />}
                    </span>
                    <span className="min-w-0">{c.label}</span>
                  </button>
                )
              })}
            </div>
            <label htmlFor={noteId} className="mt-3 mb-1.5 block text-sm font-medium text-fg">
              {needsReason ? t('governance.vote.reasonRequired') : t('governance.vote.note')}
              {!needsReason && <span className="ml-1 font-normal text-faint">{t('common.optional')}</span>}
            </label>
            <Textarea id={noteId} rows={2} value={note} onChange={(e) => setNote(e.target.value)} data-testid="vote-note"
              aria-invalid={needsReason && !note.trim() ? true : undefined}
              placeholder={needsReason ? t('governance.vote.reasonPlaceholder') : ''} />
          </fieldset>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" loading={vote.isPending} disabled={waiting || !pick || (needsReason && !note.trim())} data-testid="vote-submit">
              {mine ? t('governance.vote.change') : t('governance.vote.cast')}
            </Button>
            {waiting && tally && (
              <span className="flex items-center gap-1.5 text-sm text-muted"><Hourglass aria-hidden className="h-3.5 w-3.5 text-warning" strokeWidth={1.75} />{t('governance.vote.notYetOpen')}</span>
            )}
            {!waiting && <span className="text-xs text-muted">{t('governance.vote.changeUntilClose')}</span>}
          </div>
          <ErrorNote error={vote.error} />
        </form>
      )}
    </section>
  )
}

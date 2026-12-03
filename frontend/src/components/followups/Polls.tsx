import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Lock, Vote } from 'lucide-react'
import { api } from '../../api/client'
import { chosen, outcomeTone, pollTone, share, toggleChoice, turnout } from '../../lib/followups'
import { fullDate, num } from '../../lib/format'
import type { Poll, PollInput, PollKind, PollResult, PollRule } from '../../types'
import { Badge, Button, Checkbox, Dialog, ErrorNote, Field, Input, Notice, Progress, RelTime, Select, Switch, Textarea, cn, useToast } from '../ui'
import { useRefreshFollowups } from './shared'
function Bar({ label, value, count, win }: { label: string; value: number; count: number; win: boolean }) {
  const { t } = useTranslation()
  return (
    <li className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)_5rem] items-center gap-3 text-sm">
      <span className={cn('truncate', win ? 'font-medium text-fg' : 'text-muted')}>{label}</span>
      <span className="h-2 overflow-hidden rounded-full bg-subtle" aria-hidden><span className={cn('block h-full rounded-full', win ? 'bg-success' : 'bg-faint')} style={{ width: `${Math.min(100, value)}%` }} /></span>
      <span className="text-right tabular-nums text-fg">{num(value, { maximumFractionDigits: 1 })}% <span className="text-muted">· {t('followups.poll.votes', { count })}</span></span>
    </li>
  )
}
function ResultView({ poll, result }: { poll: Poll; result: PollResult }) {
  const { t } = useTranslation()
  const labels = chosen(poll, result).join(', ')
  const options = poll.options.filter((o) => !(poll.kind === 'approval' && o.id === 'abstain'))
  return (
    <div className="space-y-3" data-testid="poll-result">
      <Notice tone={outcomeTone(result.outcome) === 'success' ? 'success' : outcomeTone(result.outcome) === 'danger' ? 'danger' : 'warning'}>
        {t(`followups.poll.outcome.${result.outcome}`, { label: labels })}
      </Notice>
      <ul className="space-y-1.5">
        {options.map((o) => <Bar key={o.id} label={o.label} value={share(result, o.id)} count={result.counts[o.id] ?? 0} win={result.winner === o.id || result.selected.includes(o.id)} />)}
      </ul>
      <p className="text-xs text-muted tabular-nums">{t('followups.poll.tally', { turnout: result.turnout, eligible: result.eligible, abstained: result.abstained })}</p>
    </div>
  )
}
function VoteForm({ poll, extensyvId }: { poll: Poll; extensyvId: string }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const [picked, setPicked] = useState<string[] | null>(null)
  const current = picked ?? poll.my_vote?.options.filter((o) => !(poll.kind === 'approval' && o === 'abstain')) ?? []
  const options = poll.options.filter((o) => !(poll.kind === 'approval' && o.id === 'abstain'))
  const cast = useMutation({
    mutationFn: (opts: string[]) => api.pollVote(extensyvId, poll.id, opts),
    onSuccess: () => { setPicked(null); toast(t('followups.poll.recorded'), 'success') },
    onSettled: refresh,
  })
  const multi = poll.kind === 'multi' && poll.max_choices > 1
  const locked = poll.have_voted && !poll.allow_change
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); cast.mutate(current) }} data-testid="vote-form">
      <fieldset disabled={locked}>
        <legend className="mb-1.5 text-sm font-medium text-fg">{multi ? t('followups.poll.chooseMany', { count: poll.max_choices }) : t('followups.poll.chooseOne')}</legend>
        <div role={multi ? 'group' : 'radiogroup'} className="flex flex-wrap gap-2">
          {options.map((o) => {
            const on = current.includes(o.id)
            return (
              <button key={o.id} type="button" role={multi ? 'checkbox' : 'radio'} aria-checked={on} data-testid={`vote-${o.id}`}
                onClick={() => setPicked(toggleChoice(poll, current, o.id))}
                className={cn('inline-flex h-8 items-center rounded-md border px-3 text-base pointer-coarse:h-11 disabled:opacity-50',
                  on ? 'border-fg bg-selected font-medium text-fg shadow-panel' : 'border-border-strong bg-panel text-muted hover:text-fg')}>
                {o.label}
              </button>
            )
          })}
        </div>
      </fieldset>
      <p className="text-sm text-muted">{poll.secret ? t('followups.poll.noteSecret') : t('followups.poll.noteOpen')}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" loading={cast.isPending} disabled={locked} data-testid="vote-send">
          {current.length === 0 ? t('followups.poll.abstain') : poll.have_voted ? t('followups.poll.change') : t('followups.poll.cast')}
        </Button>
        {poll.have_voted && poll.my_vote && (
          <span className="text-sm text-muted" data-testid="my-vote">
            {poll.my_vote.options.length ? t('followups.poll.voted', { choice: poll.options.filter((o) => poll.my_vote!.options.includes(o.id)).map((o) => o.label).join(', ') }) : t('followups.poll.abstained')}
            {' · '}{t('followups.poll.receipt', { receipt: poll.my_vote.receipt.slice(-8) })}
          </span>
        )}
      </div>
      {locked && <p className="text-sm text-muted">{t('followups.poll.finalNoChange')}</p>}
      <ErrorNote error={cast.error} />
    </form>
  )
}
/** One poll: the question, who has voted, the ballot while it is open, the result once it has closed. */
export function PollCard({ poll, extensyvId, isOwner }: { poll: Poll; extensyvId: string; isOwner: boolean }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const close = useMutation({ mutationFn: () => api.closePoll(extensyvId, poll.id), onSuccess: () => toast(t('followups.poll.closedToast'), 'success'), onSettled: refresh })
  const cancel = useMutation({ mutationFn: () => api.cancelPoll(extensyvId, poll.id), onSettled: refresh })
  const tr = turnout(poll)
  return (
    <article className="px-4 py-4" data-testid="poll" data-status={poll.status} aria-label={poll.title}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="flex flex-wrap items-center gap-2 text-md font-medium text-fg"><Vote aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{poll.title}</h3>
          {poll.detail && <p className="mt-1 max-w-[72ch] whitespace-pre-wrap text-base text-muted">{poll.detail}</p>}
        </div>
        <Badge tone={pollTone[poll.status]}>{t(`followups.poll.status.${poll.status}`)}</Badge>
      </div>
      <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
        <span>{t(`followups.poll.kind.${poll.kind}`)}</span>
        <span>{poll.rule === 'threshold' ? t('followups.poll.rule.threshold', { percent: poll.threshold }) : t(`followups.poll.rule.${poll.rule}`)}</span>
        {poll.quorum > 0 && <span>{t('followups.poll.quorum', { percent: poll.quorum })}</span>}
        <span className="inline-flex items-center gap-1">{poll.secret && <Lock aria-hidden className="h-3 w-3" strokeWidth={1.75} />}{poll.secret ? t('followups.poll.secret') : t('followups.poll.openBallot')}</span>
        {poll.closes_at && poll.status === 'open' && <span>{t('followups.poll.closes')} <RelTime iso={poll.closes_at} /></span>}
        {poll.status === 'closed' && poll.closed_reason && <span>{t(`followups.poll.closedBy.${poll.closed_reason}`)}</span>}
      </p>
      <div className="mt-3 space-y-1">
        <div className="flex items-center justify-between text-sm text-muted"><span className="tabular-nums">{t('followups.poll.turnout', { voted: tr.voted, voters: tr.voters })}</span></div>
        <Progress value={tr.voted} total={Math.max(1, tr.voters)} />
      </div>
      <div className="mt-4 space-y-3">
        {poll.status === 'open' && poll.eligible && <VoteForm poll={poll} extensyvId={extensyvId} />}
        {poll.status === 'open' && !poll.eligible && <p className="text-sm text-muted">{t('followups.poll.notAsked')}</p>}
        {poll.status === 'open' && poll.running && <div><h4 className="mb-1.5 text-sm font-semibold text-fg">{t('followups.poll.running')}</h4><ResultView poll={poll} result={poll.running} /></div>}
        {poll.status === 'closed' && poll.result && <ResultView poll={poll} result={poll.result} />}
        {poll.votes && poll.votes.length > 0 && (
          <details className="text-sm"><summary className="cursor-pointer text-muted hover:text-fg">{t('followups.poll.whoChose')}</summary>
            <ul className="mt-1.5 space-y-1" data-testid="poll-votes">
              {poll.votes.map((v) => <li key={v.user_id} className="text-fg">{v.name}: <span className="text-muted">{v.options.length ? poll.options.filter((o) => v.options.includes(o.id)).map((o) => o.label).join(', ') : t('followups.poll.abstained')}</span></li>)}
            </ul>
          </details>
        )}
        {isOwner && poll.status === 'open' && poll.pending && poll.pending.length > 0 && (
          <p className="text-sm text-muted" data-testid="poll-pending">{t('followups.poll.pending')}: {poll.pending.map((p) => p.name).join(', ')}</p>
        )}
      </div>
      {isOwner && poll.status === 'open' && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="sm" loading={close.isPending} onClick={() => close.mutate()} data-testid="poll-close">{t('followups.poll.close')}</Button>
          <Button size="sm" variant="ghost" loading={cancel.isPending} onClick={() => cancel.mutate()} data-testid="poll-cancel">{t('followups.poll.withdraw')}</Button>
        </div>
      )}
      <ErrorNote error={close.error ?? cancel.error} />
      <p className="mt-2 text-xs text-faint">{poll.created_by_name && t('followups.createdBy', { name: poll.created_by_name })} · {fullDate(poll.created_at)}</p>
    </article>
  )
}
const KINDS: PollKind[] = ['single', 'multi', 'approval']
const RULES: PollRule[] = ['plurality', 'majority', 'unanimous', 'threshold']
/** The new-poll form. Only the owner of a started Extensyv gets here; the server checks it again. */
export function PollDialog({ open, onClose, extensyvId, people }: { open: boolean; onClose: () => void; extensyvId: string; people: { id: string; name: string }[] }) {
  const { t } = useTranslation()
  const toast = useToast()
  const refresh = useRefreshFollowups()
  const [title, setTitle] = useState('')
  const [detail, setDetail] = useState('')
  const [kind, setKind] = useState<PollKind>('single')
  const [options, setOptions] = useState('')
  const [maxChoices, setMaxChoices] = useState('2')
  const [rule, setRule] = useState<PollRule>('plurality')
  const [threshold, setThreshold] = useState('60')
  const [quorum, setQuorum] = useState('0')
  const [secret, setSecret] = useState(false)
  const [allowChange, setAllowChange] = useState(true)
  const [showProgress, setShowProgress] = useState(false)
  const [closes, setCloses] = useState('')
  const [voters, setVoters] = useState<string[]>(people.map((p) => p.id))
  const lines = options.split('\n').map((x) => x.trim()).filter(Boolean)
  const ready = title.trim() && (kind === 'approval' || (lines.length >= 2 && lines.length <= 12)) && voters.length > 0 && (rule !== 'threshold' || Number(threshold) >= 1)
  const create = useMutation({
    mutationFn: () => {
      const body: PollInput = {
        title: title.trim(), detail: detail.trim(), kind, options: kind === 'approval' ? [] : lines, rule, secret, allow_change: allowChange,
        show_progress: secret ? false : showProgress, quorum: Number(quorum) || 0, voters: voters.length === people.length ? null : voters,
        closes_at: closes ? new Date(closes).toISOString() : null,
        ...(kind === 'multi' ? { max_choices: Math.max(1, Math.min(Number(maxChoices) || 2, lines.length || 2)) } : {}),
        ...(rule === 'threshold' ? { threshold: Number(threshold) } : {}),
      }
      return api.createPoll(extensyvId, body)
    },
    onSuccess: () => { toast(t('followups.poll.created'), 'success'); onClose() },
    onSettled: refresh,
  })
  return (
    <Dialog open={open} onClose={onClose} title={t('followups.poll.newTitle')} description={t('followups.poll.advisory')}
      footer={<>
        <Button variant="ghost" onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="primary" disabled={!ready} loading={create.isPending} onClick={() => create.mutate()} data-testid="poll-create">{t('followups.poll.open')}</Button>
      </>}>
      <div className="space-y-4" data-testid="poll-form">
        <Field label={t('followups.poll.question')}><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} data-testid="poll-title" /></Field>
        <Field label={t('followups.poll.detail')} optional><Textarea rows={2} value={detail} onChange={(e) => setDetail(e.target.value)} maxLength={4000} /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('followups.poll.kindLabel')}>
            <Select value={kind} onChange={(e) => setKind(e.target.value as PollKind)} data-testid="poll-kind">
              {KINDS.map((k) => <option key={k} value={k}>{t(`followups.poll.kind.${k}`)}</option>)}
            </Select>
          </Field>
          <Field label={t('followups.poll.ruleLabel')}>
            <Select value={rule} onChange={(e) => setRule(e.target.value as PollRule)} data-testid="poll-rule">
              {RULES.filter((r) => kind !== 'multi' || r === 'plurality' || r === 'threshold').map((r) => <option key={r} value={r}>{r === 'threshold' ? t('followups.poll.rule.thresholdName') : t(`followups.poll.rule.${r}`)}</option>)}
            </Select>
          </Field>
        </div>
        {kind !== 'approval' && (
          <Field label={t('followups.poll.options')} hint={t('followups.poll.optionsHint')}>
            <Textarea rows={4} value={options} onChange={(e) => setOptions(e.target.value)} data-testid="poll-options" />
          </Field>
        )}
        <div className="grid gap-4 sm:grid-cols-3">
          {kind === 'multi' && <Field label={t('followups.poll.maxChoices')}><Input type="number" min={1} max={12} value={maxChoices} onChange={(e) => setMaxChoices(e.target.value)} className="tabular-nums" /></Field>}
          {rule === 'threshold' && <Field label={t('followups.poll.thresholdLabel')}><Input type="number" min={1} max={100} value={threshold} onChange={(e) => setThreshold(e.target.value)} className="tabular-nums" /></Field>}
          <Field label={t('followups.poll.quorumLabel')} hint={t('followups.poll.quorumHint')}><Input type="number" min={0} max={100} value={quorum} onChange={(e) => setQuorum(e.target.value)} className="tabular-nums" /></Field>
          <Field label={t('followups.poll.closesLabel')} optional><Input type="datetime-local" value={closes} onChange={(e) => setCloses(e.target.value)} /></Field>
        </div>
        <div>
          <Switch checked={secret} onCheckedChange={(v) => { setSecret(v); if (v) setShowProgress(false) }} label={t('followups.poll.secretLabel')} description={t('followups.poll.secretHint')} />
          <Switch checked={allowChange} onCheckedChange={setAllowChange} label={t('followups.poll.allowChange')} />
          <Switch checked={showProgress && !secret} disabled={secret} onCheckedChange={setShowProgress} label={t('followups.poll.showProgress')} description={t('followups.poll.showProgressHint')} />
        </div>
        <fieldset>
          <legend className="mb-1 text-sm font-medium text-fg">{t('followups.poll.voters')}</legend>
          <div className="grid gap-x-4 sm:grid-cols-2">
            {people.map((p) => <Checkbox key={p.id} label={p.name} checked={voters.includes(p.id)} onChange={(e) => setVoters(e.target.checked ? [...voters, p.id] : voters.filter((x) => x !== p.id))} />)}
          </div>
        </fieldset>
        <ErrorNote error={create.error} />
      </div>
    </Dialog>
  )
}

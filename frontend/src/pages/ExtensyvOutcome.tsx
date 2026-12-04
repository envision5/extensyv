import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'
import { CircleCheck, CircleX, Hourglass, LoaderCircle, RotateCcw } from 'lucide-react'
import { api, useMyId } from '../api/client'
import { usePollWhenOffline } from '../api/live'
import { ActionItemsTable } from '../components/actions/ActionItems'
import FormatStateChip from '../components/formats/FormatStateChip'
import { OutcomeBody, type OutcomeCtx } from '../components/formats/Outcome'
import UpdateComposer from '../components/formats/UpdateComposer'
import {
  Button, ButtonLink, Dialog, EmptyState, ErrorNote, ErrorState, Field, Panel, PanelHeader, RelTime, Skeleton, SkeletonGroup, Textarea,
  useToast,
} from '../components/ui'
import { formatLabel } from '../lib/format'
import { isDecisionFormat } from '../lib/extensyv'
import { useFormatView, useExtensyv } from './ExtensyvPage'

function ApproveButton({ extensyvId }: { extensyvId: string }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const approve = useMutation({
    mutationFn: () => api.approveOutcome(extensyvId, note.trim()),
    onSuccess: () => { setOpen(false); toast(t('formats.approve.done'), 'success') },
    onSettled: () => { for (const k of ['outcome', 'format', 'extensyv', 'extensyvs', 'ledger']) qc.invalidateQueries({ queryKey: [k] }) },
  })
  return (
    <>
      <Button variant="primary" onClick={() => setOpen(true)} data-testid="approve-outcome"><CircleCheck aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('formats.approve.button')}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={t('formats.approve.title')} description={t('formats.approve.body')}
        footer={<>
          <Button variant="ghost" onClick={() => setOpen(false)}>{t('common.cancel')}</Button>
          <Button variant="primary" loading={approve.isPending} onClick={() => approve.mutate()} data-testid="approve-confirm">{t('formats.approve.button')}</Button>
        </>}>
        <Field label={t('formats.approve.note')} hint={t('formats.approve.noteHint')} optional><Textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <div className="mt-3 empty:hidden"><ErrorNote error={approve.error} /></div>
      </Dialog>
    </>
  )
}

/** The artifact a non-decision format produces, rendered by kind, with approve, run again and the action items. */
export default function ExtensyvOutcome() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const me = useMyId()
  const qc = useQueryClient()
  const poll = usePollWhenOffline()
  const { data: m } = useExtensyv(id)
  const f = useFormatView(id, !!m && !isDecisionFormat(m))
  const hasOutcome = !!f.data?.outcome
  const outcome = useQuery({ queryKey: ['outcome', id], queryFn: () => api.outcome(id), enabled: hasOutcome, refetchInterval: poll })
  const ledger = useQuery({ queryKey: ['ledger', id, 'outcome'], queryFn: () => api.ledger(id), enabled: m?.format === 'conversation_prep' && hasOutcome })
  const rerun = useMutation({
    mutationFn: () => api.runFormat(id),
    onSettled: () => { qc.invalidateQueries({ queryKey: ['format', id] }); qc.invalidateQueries({ queryKey: ['outcome', id] }) },
  })
  if (!m) {
    return <SkeletonGroup className="space-y-3"><Skeleton className="h-6 w-56" /><Skeleton className="h-40 w-full rounded-lg" /></SkeletonGroup>
  }
  // The format view is disabled for a decision format, and a disabled query reports isPending forever — so the
  // format has to be checked before the pending flag, or this tab shows skeletons that never resolve.
  if (isDecisionFormat(m) || f.missing) {
    return <Panel><EmptyState title={t('formats.noOutcomeForDecision')}>{t('formats.noOutcomeForDecisionBody')}</EmptyState></Panel>
  }
  if (f.isPending) {
    return <SkeletonGroup className="space-y-3"><Skeleton className="h-6 w-56" /><Skeleton className="h-40 w-full rounded-lg" /></SkeletonGroup>
  }
  if (f.error) return <Panel><ErrorState error={f.error} onRetry={() => f.refetch()} /></Panel>
  const v = f.data!
  const o = outcome.data ?? v.outcome
  const isOwner = m.owner_id === me
  const participant = m.participants.some((p) => p.user_id === me)
  const approved = o?.status === 'approved'
  const open = m.status !== 'closed' && !approved
  const nameOf = (u: string | null | undefined) => (u ? m.participants.find((p) => p.user_id === u)?.name ?? u : '—')
  const ctx: OutcomeCtx = {
    extensyvId: id, me, isOwner, open, nameOf, people: m.participants.map((p) => ({ id: p.user_id, name: p.name })),
    decisions: m.decision_summaries.map((d) => ({ id: d.id, title: d.title })), ledger: ledger.data,
  }
  const canRerun = isOwner && m.status === 'running' && !approved && (v.state === 'outcome_ready' || v.state === 'failed')
  const composer = (m.format === 'status' || m.format === 'retro') && participant && open && m.status !== 'closed'
  return (
    <div className={composer ? 'grid gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]' : ''}>
      <div className="min-w-0 space-y-6">
        <Panel data-testid="outcome">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
            <div className="min-w-0">
              <h2 className="flex flex-wrap items-center gap-2 text-lg font-semibold text-fg">
                {o ? t(`formats.kind.${o.kind}`) : formatLabel(m.format)}<FormatStateChip state={v.state} />
              </h2>
              <p className="mt-0.5 text-sm text-muted">
                {approved && o?.approved_by ? <>{t('formats.approvedBy', { name: nameOf(o.approved_by) })} <RelTime iso={o.approved_at} /></>
                  : o ? <>{t('formats.waitingFor', { name: nameOf(o.approver_id) })} · {t('formats.updated')} <RelTime iso={o.updated_at} /></>
                    : t(`formats.produces.${m.format}`)}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {canRerun && <Button onClick={() => rerun.mutate()} loading={rerun.isPending} data-testid="run-again"><RotateCcw aria-hidden className="h-4 w-4" strokeWidth={1.5} />{t('formats.runAgain')}</Button>}
              {o && !approved && o.approver_id === me && m.status !== 'closed' && <ApproveButton extensyvId={id} />}
            </div>
          </div>
          <div className="px-4 py-4 sm:px-5">
            <ErrorNote error={rerun.error} />
            {o ? <OutcomeBody o={o} ctx={ctx} /> : v.state === 'waiting' ? (
              <EmptyState compact icon={Hourglass} title={t('formats.empty.waiting')}>{t('formats.empty.waitingBody')}</EmptyState>
            ) : v.state === 'failed' ? (
              <EmptyState compact icon={CircleX} title={t('formats.empty.failed')} action={canRerun && <Button onClick={() => rerun.mutate()} loading={rerun.isPending}>{t('formats.runAgain')}</Button>}>{t('formats.empty.failedBody')}</EmptyState>
            ) : (
              <EmptyState compact icon={LoaderCircle} title={t('formats.empty.running')} action={<ButtonLink to={`/extensyvs/${id}/room`} size="sm">{t('formats.empty.watch')}</ButtonLink>}>
                {t('formats.empty.runningBody', { count: v.entries.length })}
              </EmptyState>
            )}
          </div>
        </Panel>
        {outcome.data && outcome.data.action_items.length > 0 && (
          <Panel>
            <PanelHeader title={t('formats.actionItems', { count: outcome.data.action_items.length })} />
            <ActionItemsTable rows={outcome.data.action_items} me={me} ownerOf={() => m.owner_id} />
          </Panel>
        )}
      </div>
      {composer && (
        <aside className="min-w-0">
          <Panel className="lg:sticky lg:top-0">
            <PanelHeader title={t(m.format === 'status' ? 'formats.update.title' : 'formats.update.retroTitle')} />
            <div className="p-4"><UpdateComposer extensyvId={id} format={m.format as 'status' | 'retro'} /></div>
          </Panel>
        </aside>
      )}
    </div>
  )
}

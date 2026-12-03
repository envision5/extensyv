import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Lock, ShieldCheck } from 'lucide-react'
import { api } from '../../api/client'
import { Badge, Button, EmptyState, ErrorNote, ErrorState, Panel, PanelHeader, Progress, RelTime, Select, SkeletonList, Textarea } from '../ui'
import { flowTone, progress, shortHash, stepActions, stepTone } from '../../lib/flows'
import type { Flow, FlowStep, WaitingStep } from '../../types'
const FLOW_KEYS = [['flows'], ['flow-insights']] as const
function useRefresh() {
  const qc = useQueryClient()
  return () => {
    for (const k of FLOW_KEYS) qc.invalidateQueries({ queryKey: [...k] })
    for (const k of ['action-items', 'extensyvs', 'ledger', 'documents']) qc.invalidateQueries({ queryKey: [k] })
  }
}
function ReservedBadge({ step }: { step: FlowStep }) {
  const { t } = useTranslation()
  if (!step.hold?.classes.length) return null
  const classes = step.hold.classes.map((c) => t(`reserved.classes.${c}.label`)).join(', ')
  return (
    <Badge tone="warning" dot={false} className="gap-1" title={t('flows.reservedHint')}>
      <ShieldCheck aria-hidden className="h-3 w-3" strokeWidth={1.75} />{t('flows.reservedBy', { classes })}
    </Badge>
  )
}
/** One step: what it is, who has it, why it waits, and the buttons this person is allowed to press. */
export function FlowStepRow({ step, flow, canSteer, flowStatus }: { step: FlowStep; flow?: Flow; canSteer: boolean; flowStatus: Flow['status'] }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const [note, setNote] = useState('')
  const answer = useMutation({ mutationFn: (a: Parameters<typeof api.answerFlowStep>[1]) => api.answerFlowStep(step.id, a, note), onSuccess: refresh })
  const release = useMutation({ mutationFn: (a: Parameters<typeof api.releaseFlowStep>[1]) => api.releaseFlowStep(step.id, a, note), onSuccess: refresh })
  const retry = useMutation({ mutationFn: () => api.retryFlowStep(step.id), onSuccess: refresh })
  const skip = useMutation({ mutationFn: () => api.skipFlowStep(step.id), onSuccess: refresh })
  const remove = useMutation({ mutationFn: () => api.removeFlowStep(step.flow_id, step.id), onSuccess: refresh })
  const users = useQuery({ queryKey: ['users'], queryFn: api.users, enabled: flowStatus === 'proposed' && canSteer, staleTime: 60_000 })
  const reassign = useMutation({ mutationFn: (owner_id: string) => api.editFlowStep(step.flow_id, step.id, { owner_id }), onSuccess: refresh })
  const actions = stepActions(step, canSteer)
  const extensyvId = flow?.extensyv_id ?? (step as Partial<WaitingStep>).extensyv_id
  const needsNote = actions.some((a) => a.kind === 'answer' || a.kind === 'release')
  const error = answer.error ?? release.error ?? retry.error ?? skip.error ?? remove.error ?? reassign.error
  return (
    <li className="px-4 py-3" data-testid={`flow-step-${step.key}`} data-status={step.status}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-base font-medium text-fg">{step.title}</span>
            <Badge dot={false}>{t(`flows.kind.${step.kind}`)}</Badge>
            {step.locked && <Badge dot={false} className="gap-1"><Lock aria-hidden className="h-3 w-3" strokeWidth={1.75} />{t('flows.locked')}</Badge>}
            <ReservedBadge step={step} />
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-sm text-muted">
            <span>{t('flows.owner')}: {step.owner_name ?? t('flows.unassigned')}</span>
            {step.due_at && <span className={step.overdue ? 'text-danger' : undefined}>{step.overdue ? t('flows.overdue') : t('flows.due')} <RelTime iso={step.due_at} /></span>}
            {flow && <span className="text-xs">{shortHash(flow.anchor.hash) && ''}</span>}
          </div>
          {step.last_error && step.status !== 'done' && <p className="mt-1 text-sm text-danger">{step.last_error}</p>}
          {step.ref && extensyvId && (
            <p className="mt-1 text-sm" data-testid="step-followup">
              <Link className="font-medium text-fg underline underline-offset-2" to={`/extensyvs/${extensyvId}/followups`}>{t(`flows.followup.${step.ref.type}`)}</Link>
              {step.status === 'awaiting_human' && <span className="text-muted"> · {t('flows.followup.waitingOn', { count: step.ref.pending })}{step.can_act ? ` · ${t('flows.followup.yourTurn')}` : ''}</span>}
            </p>
          )}
        </div>
        <Badge tone={stepTone[step.status]}>{t(`flows.stepStatus.${step.status}`)}</Badge>
      </div>
      {needsNote && (
        <label className="mt-2 block text-xs text-muted">{t('flows.noteLabel')}
          <Textarea rows={1} value={note} onChange={(e) => setNote(e.target.value)} className="mt-1" maxLength={2000} />
        </label>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {actions.map((a) => {
          if (a.kind === 'answer') return a.answers.map((ans) => (
            <Button key={ans} size="sm" variant={ans === 'reject' || ans === 'no' ? 'secondary' : 'primary'} loading={answer.isPending && answer.variables === ans}
              onClick={() => answer.mutate(ans)} data-testid={`step-answer-${ans}`}>{t(`flows.answer.${ans}`)}</Button>))
          if (a.kind === 'release') return a.actions.map((act) => (
            <Button key={act} size="sm" variant={act === 'approve' ? 'primary' : 'secondary'} loading={release.isPending && release.variables === act}
              onClick={() => release.mutate(act)} data-testid={`step-release-${act}`}>{t(`flows.release.${act}`)}</Button>))
          return <Button key="retry" size="sm" loading={retry.isPending} onClick={() => retry.mutate()} data-testid="step-retry">{t('flows.action.retry')}</Button>
        })}
        {canSteer && ['failed', 'held', 'awaiting_human', 'cancelled'].includes(step.status) && (
          <Button size="sm" variant="ghost" loading={skip.isPending} onClick={() => skip.mutate()} data-testid="step-skip">{t('flows.action.skip')}</Button>
        )}
        {flowStatus === 'proposed' && canSteer && (
          <>
            <Select aria-label={t('flows.owner')} value={step.owner_id ?? ''} onChange={(e) => reassign.mutate(e.target.value)} className="h-7 w-44 text-sm">
              {(users.data ?? []).filter((u) => !u.guest).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
              {!users.data && step.owner_id && <option value={step.owner_id}>{step.owner_name}</option>}
            </Select>
            {!step.locked && <Button size="sm" variant="ghost" loading={remove.isPending} onClick={() => remove.mutate()} data-testid="step-remove">{t('flows.action.remove')}</Button>}
          </>
        )}
      </div>
      <ErrorNote error={error} />
    </li>
  )
}
function FlowCard({ flow }: { flow: Flow }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const accept = useMutation({ mutationFn: () => api.acceptFlow(flow.id), onSuccess: refresh })
  const reject = useMutation({ mutationFn: () => api.rejectFlow(flow.id), onSuccess: refresh })
  const cancel = useMutation({ mutationFn: () => api.cancelFlow(flow.id), onSuccess: refresh })
  const p = progress(flow.steps)
  const open = !['done', 'cancelled', 'rejected'].includes(flow.status)
  return (
    <Panel data-testid="flow" data-status={flow.status}>
      <PanelHeader
        title={<span className="flex flex-wrap items-center gap-2">{flow.title || t('flows.title')}<Badge tone={flowTone[flow.status]}>{t(`flows.status.${flow.status}`)}</Badge></span>}
        action={flow.can_steer && (
          <span className="flex items-center gap-2">
            {flow.status === 'proposed' && <>
              <Button size="sm" variant="primary" loading={accept.isPending} onClick={() => accept.mutate()} data-testid="flow-accept">{t('flows.action.accept')}</Button>
              <Button size="sm" loading={reject.isPending} onClick={() => reject.mutate()} data-testid="flow-reject">{t('flows.action.reject')}</Button>
            </>}
            {open && flow.status !== 'proposed' && <Button size="sm" variant="ghost" loading={cancel.isPending} onClick={() => cancel.mutate()} data-testid="flow-cancel">{t('flows.action.cancel')}</Button>}
          </span>
        )}
      />
      <div className="space-y-2 border-b border-border px-4 py-3 text-sm text-muted">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span title={flow.anchor.hash} data-testid="flow-anchor">{t('flows.authorizedBy', { event: flow.anchor.event, hash: shortHash(flow.anchor.hash) })}</span>
          <span className="tabular-nums">{t('flows.progress', { done: p.done, total: p.total })}</span>
        </div>
        <Progress value={p.done} total={p.total} />
        {flow.proposer?.status === 'abstained' && <p className="text-warning" data-testid="flow-abstained">{t('flows.proposerAbstained')}</p>}
        {flow.proposer?.status === 'ok' && flow.proposer.note && <p>{t('flows.proposerNote', { note: flow.proposer.note })}</p>}
      </div>
      <ul className="divide-y divide-border" data-testid="flow-steps">
        {flow.steps.map((s) => <FlowStepRow key={s.id} step={s} flow={flow} canSteer={flow.can_steer} flowStatus={flow.status} />)}
      </ul>
      <ErrorNote error={accept.error ?? reject.error ?? cancel.error} />
    </Panel>
  )
}
/** The Flow tab of an Extensyv. */
export function ExtensyvFlows({ extensyvId }: { extensyvId: string }) {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['flows', extensyvId], queryFn: () => api.extensyvFlows(extensyvId), refetchInterval: 15_000 })
  if (q.isPending) return <SkeletonList rows={4} />
  if (q.error) return <Panel><ErrorState error={q.error} onRetry={() => q.refetch()} /></Panel>
  if (!q.data.length) return <Panel><EmptyState icon={ShieldCheck} title={t('flows.empty')}>{t('flows.emptyBody')}</EmptyState></Panel>
  return <div className="space-y-4">{q.data.map((f) => <FlowCard key={f.id} flow={f} />)}</div>
}
/** Steps waiting on me, and steps in my Extensyvs waiting on others. Shown on the Action items page. */
export function WaitingOnMe() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['flows', 'waiting'], queryFn: api.flowsWaiting, refetchInterval: 20_000, retry: false })
  const seen = (q.data?.waiting_on_me ?? []).map((s) => s.id).join('|')
  useEffect(() => {  // opening the list is an acknowledgement
    for (const id of seen ? seen.split('|') : []) void api.ackPing('flow_step', id).catch(() => undefined)
  }, [seen])
  if (q.isPending || q.error || !q.data) return null
  const { waiting_on_me: mine, i_am_waiting_on: theirs } = q.data
  if (!mine.length && !theirs.length) return null
  const list = (rows: WaitingStep[], canAct: boolean) => (
    <ul className="divide-y divide-border">
      {rows.map((s) => (
        <div key={s.id}>
          <FlowStepRow step={s} canSteer={false} flowStatus="active" />
          <p className="-mt-1 px-4 pb-2 text-xs text-muted"><Link className="underline" to={`/extensyvs/${s.extensyv_id}/flow`}>{s.extensyv_title}</Link> · {s.flow_title}{!canAct && s.owner_name ? ` · ${s.owner_name}` : ''}</p>
        </div>
      ))}
    </ul>
  )
  return (
    <div className="mb-4 space-y-4" data-testid="flows-waiting">
      {mine.length > 0 && <Panel><PanelHeader title={t('flows.waitingOnMe')} />{list(mine, true)}</Panel>}
      {theirs.length > 0 && <Panel><PanelHeader title={t('flows.iAmWaitingOn')} />{list(theirs, false)}</Panel>}
    </div>
  )
}
/** Organization-level follow-through numbers, for the Insights page. */
export function FlowInsightsPanel() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['flow-insights'], queryFn: api.flowInsights, retry: false })
  if (q.isPending || q.error || !q.data) return null
  const d = q.data
  return (
    <Panel data-testid="flow-insights">
      <PanelHeader title={t('flows.insights.title')} />
      <p className="px-4 pt-3 text-sm text-muted">{t('flows.insights.lead')}</p>
      {d.templates.length === 0 ? <p className="px-4 py-3 text-sm text-muted">{t('flows.insights.none')}</p> : (
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-muted"><tr>
            <th className="px-4 py-2">{t('flows.title')}</th><th className="px-2 py-2">{t('flows.insights.started')}</th>
            <th className="px-2 py-2">{t('flows.insights.finished')}</th><th className="px-2 py-2">{t('flows.insights.completion')}</th>
            <th className="px-2 py-2">{t('flows.insights.median')}</th>
          </tr></thead>
          <tbody className="divide-y divide-border">
            {d.templates.map((r) => (
              <tr key={r.key}>
                <td className="px-4 py-2 text-fg">{r.name}</td><td className="px-2 py-2 tabular-nums">{r.started}</td>
                <td className="px-2 py-2 tabular-nums">{r.done}</td>
                <td className="px-2 py-2 tabular-nums">{r.completion_rate === null ? t('flows.insights.notEnough') : `${Math.round(r.completion_rate * 100)}%`}</td>
                <td className="px-2 py-2 tabular-nums">{r.median_hours_to_done === null ? '—' : t('flows.insights.hours', { count: r.median_hours_to_done })}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="px-4 py-3 text-sm text-muted">{t('flows.insights.lateSteps')}: <span className="tabular-nums text-fg">{d.steps.late}</span>
        {d.steps.most_late.length > 0 && <> · {t('flows.insights.mostLate')}: {d.steps.most_late.map((m) => `${m.key} (${m.late})`).join(', ')}</>}</p>
    </Panel>
  )
}

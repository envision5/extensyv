import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { ListTodo, Plus } from 'lucide-react'
import { api, isMissing, optional, useMe } from '../api/client'
import { useExtensyvs } from '../api/queries'
import { ACTION_STATUSES, ActionItemDialog, ActionItemsTable, isOverdue } from '../components/actions/ActionItems'
import { Button, EmptyState, PageHeader, Panel, Select, cn } from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import { WaitingOnMe } from '../components/flows/Flows'
import { FollowUpsWaiting } from '../components/followups/FollowUps'

/** Follow-ups from the Extensyvs: mine or everything I take part in, by status, overdue first in line. */
export default function ActionItems() {
  const { t } = useTranslation()
  const me = useMe().data!
  const [params, setParams] = useSearchParams()
  const scope = params.get('scope') === 'all' ? 'all' : 'mine'
  const status = params.get('status') ?? 'open'
  const [creating, setCreating] = useState(false)
  useBreadcrumbs([{ label: t('nav.actionItems') }])
  const extensyvs = useExtensyvs()
  const items = useQuery({
    queryKey: ['action-items', scope, status],
    queryFn: async () => {
      // "open" means open and in progress: ask for everything and filter here
      const rows = await api.actionItems({ mine: scope === 'mine', status: status === 'open' || status === 'any' ? undefined : status })
      return status === 'open' ? rows.filter((a) => a.status === 'open' || a.status === 'in_progress') : rows
    },
    ...optional,
  })
  const set = (k: string, v: string, dflt: string) => { const n = new URLSearchParams(params); if (v === dflt) n.delete(k); else n.set(k, v); setParams(n, { replace: true }) }
  const ownerOf = (mid: string) => extensyvs.data?.find((m) => m.id === mid)?.owner_id
  const writable = (extensyvs.data ?? []).filter((m) => m.status !== 'closed' && m.participants.some((p) => p.user_id === me.user.id))
  const canCreate = me.membership.role !== 'auditor' && writable.length > 0
  const overdue = (items.data ?? []).filter((a) => isOverdue(a)).length
  const proposed = (items.data ?? []).filter((a) => a.proposed && a.status !== 'cancelled').length
  if (isMissing(items.error)) {
    return (
      <div>
        <PageHeader title={t('actions.title')} />
        <Panel><EmptyState icon={ListTodo} title={t('actions.missing')}>{t('actions.missingBody')}</EmptyState></Panel>
      </div>
    )
  }
  const seg = (k: 'scope', v: string, label: string) => (
    <button key={v} type="button" role="radio" aria-checked={scope === v} onClick={() => set(k, v, 'mine')} data-testid={`scope-${v}`}
      className={cn('h-7 rounded-sm px-3 text-sm pointer-coarse:h-11', scope === v ? 'bg-selected font-medium text-fg' : 'text-muted hover:text-fg')}>{label}</button>
  )
  return (
    <div>
      <PageHeader
        title={items.data ? (overdue ? t('actions.overdueCount', { count: overdue }) : t('actions.openCount', { count: items.data.length })) : t('actions.title')}
        meta={<span>{scope === 'mine' ? t('actions.leadMine') : t('actions.leadAll')}{proposed > 0 && ` · ${t('actions.proposedCount', { count: proposed })}`}</span>}
        actions={canCreate && <Button variant="primary" onClick={() => setCreating(true)} data-testid="new-action"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('actions.new')}</Button>}
      />
      <FollowUpsWaiting />
      <WaitingOnMe />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-label={t('actions.scope')} className="inline-flex rounded-md border border-border-strong bg-panel p-0.5 shadow-panel">
          {seg('scope', 'mine', t('actions.mine'))}{seg('scope', 'all', t('actions.all'))}
        </div>
        <Select aria-label={t('actions.filterStatus')} value={status} onChange={(e) => set('status', e.target.value, 'open')} className="w-40" data-testid="status-filter">
          <option value="open">{t('actions.openAndProgress')}</option>
          {ACTION_STATUSES.filter((s) => s !== 'open').map((s) => <option key={s} value={s}>{t(`actions.status.${s}`)}</option>)}
          <option value="any">{t('actions.allStatuses')}</option>
        </Select>
      </div>
      <Panel>
        <ActionItemsTable
          rows={items.data} loading={items.isPending} error={items.error} onRetry={() => items.refetch()} me={me.user.id} ownerOf={ownerOf} showExtensyv
          empty={<EmptyState compact icon={ListTodo} title={status === 'open' ? t('actions.nothingToDo') : t('actions.nothingHere')}>{t('actions.emptyBody')}</EmptyState>}
        />
      </Panel>
      {creating && <ActionItemDialog open onClose={() => setCreating(false)} extensyvChoices={writable.map((m) => ({ id: m.id, title: m.title }))} />}
    </div>
  )
}

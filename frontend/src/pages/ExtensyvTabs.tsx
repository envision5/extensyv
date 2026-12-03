import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams, useSearchParams } from 'react-router-dom'
import { Plus, FileText } from 'lucide-react'
import { api, isAdminRole, useMe, useMyId } from '../api/client'
import { ActionItemDialog, ActionItemsTable, ACTION_STATUSES, isOverdue } from '../components/actions/ActionItems'
import { DocSearch, DocumentsTable, DriveImport, Uploader, useFileProviders } from '../components/documents/Documents'
import { Button, EmptyState, Panel, PanelHeader, Section, Select } from '../components/ui'
import { ExtensyvFlows } from '../components/flows/Flows'
import { ExtensyvFollowUps } from '../components/followups/FollowUps'
import { useExtensyv } from './ExtensyvPage'

/** The Extensyv's action items: proposals to accept, owners, due dates, status, tracker links. */
export function ExtensyvActions() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const me = useMyId()
  const role = useMe().data?.membership.role
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? ''
  const [creating, setCreating] = useState(false)
  const { data: m } = useExtensyv(id)
  const items = useQuery({ queryKey: ['action-items', 'extensyv', id, status], queryFn: () => api.extensyvActionItems(id, status || undefined) })
  const canWrite = role !== 'auditor' && !!m?.participants.some((p) => p.user_id === me)
  const overdue = (items.data ?? []).filter((a) => isOverdue(a)).length
  return (
    <Panel>
      <PanelHeader
        title={overdue ? t('actions.overdueCount', { count: overdue }) : t('actions.title')}
        action={
          <span className="flex items-center gap-2">
            <Select aria-label={t('actions.filterStatus')} value={status} className="w-36" data-testid="extensyv-actions-status"
              onChange={(e) => { const n = new URLSearchParams(params); if (e.target.value) n.set('status', e.target.value); else n.delete('status'); setParams(n, { replace: true }) }}>
              <option value="">{t('actions.allStatuses')}</option>
              {ACTION_STATUSES.map((s) => <option key={s} value={s}>{t(`actions.status.${s}`)}</option>)}
            </Select>
            {canWrite && <Button size="sm" variant="primary" onClick={() => setCreating(true)} data-testid="new-action"><Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />{t('actions.new')}</Button>}
          </span>
        }
      />
      <ActionItemsTable rows={items.data} loading={items.isPending} error={items.error} onRetry={() => items.refetch()} me={me} ownerOf={() => m?.owner_id} />
      {creating && <ActionItemDialog open onClose={() => setCreating(false)} extensyvId={id} />}
    </Panel>
  )
}

/** The Extensyv's documents: upload (drag and drop, with progress), import from Drive or SharePoint, search, list. */
export function ExtensyvDocuments() {
  const { t } = useTranslation()
  const { id = '' } = useParams()
  const me = useMyId()
  const role = useMe().data?.membership.role
  const qc = useQueryClient()
  const { data: m } = useExtensyv(id)
  const docs = useQuery({ queryKey: ['extensyv-documents', id], queryFn: () => api.extensyvDocuments(id) })
  const providers = useFileProviders()
  const participant = !!m?.participants.some((p) => p.user_id === me)
  const closed = m?.status === 'closed'
  // Uploading to a closed Extensyv is refused by the server ("The Extensyv is closed"), so the control is not offered:
  // a dropzone that fails after the fact wastes the upload and reads like a bug.
  const canUpload = participant && role !== 'auditor' && !closed
  return (
    <div className="space-y-6">
      {canUpload && (
        <Panel className="p-5">
          <Section title={t('documents.extensyv.uploadTitle')} description={t('documents.extensyv.uploadBody')} action={<DriveImport extensyvId={id} providers={providers} />}>
            <Uploader path={`/api/extensyvs/${id}/documents`} visibilityChoices={['extensyv', 'private']}
              onUploaded={() => qc.invalidateQueries({ queryKey: ['extensyv-documents', id] })} />
          </Section>
        </Panel>
      )}
      {participant && closed && (
        <Panel className="p-5"><p className="text-sm text-muted" data-testid="documents-closed">{t('documents.extensyv.closed')}</p></Panel>
      )}
      <Panel className="p-5">
        <Section title={t('documents.search.title')} description={t('documents.search.extensyvHint')}>
          <DocSearch extensyvId={participant ? id : undefined} />
        </Section>
      </Panel>
      <Panel>
        <PanelHeader title={t('documents.extensyv.listTitle', { count: docs.data?.length ?? 0 })} />
        <DocumentsTable rows={docs.data} loading={docs.isPending} error={docs.error} onRetry={() => docs.refetch()} me={me} isAdmin={isAdminRole(role)} queryKey={['extensyv-documents', id]}
          empty={closed ? <EmptyState compact icon={FileText} title={t('documents.emptyTitle')}>{t('documents.extensyv.emptyClosed')}</EmptyState> : undefined} />
      </Panel>
    </div>
  )
}
/** What follows the Extensyv: the flow of steps, who does them, what is held for a person. */
export function ExtensyvFlow() {
  const { id = '' } = useParams()
  return <ExtensyvFlows extensyvId={id} />
}
/** Polls, courses with grading and documents to sign: the built-in follow-ups people do themselves. */
export function ExtensyvFollowUpsTab() {
  const { id = '' } = useParams()
  const { data: m } = useExtensyv(id)
  return m ? <ExtensyvFollowUps extensyv={m} /> : null
}

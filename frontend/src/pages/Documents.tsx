import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FileText } from 'lucide-react'
import { api, isAdminRole, isMissing, optional, useMe } from '../api/client'
import { DocSearch, DocumentsTable, Uploader } from '../components/documents/Documents'
import { EmptyState, PageHeader, Panel, PanelHeader, Section } from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'

/** The organization's library: files every agent may cite. */
export default function Documents() {
  const { t } = useTranslation()
  const me = useMe().data!
  const qc = useQueryClient()
  const docs = useQuery({ queryKey: ['library'], queryFn: api.libraryDocuments, ...optional })
  useBreadcrumbs([{ label: t('nav.documents') }])
  const canUpload = me.membership.role !== 'auditor' && me.membership.role !== 'guest'
  if (isMissing(docs.error)) {
    return (
      <div>
        <PageHeader title={t('nav.documents')} />
        <Panel><EmptyState icon={FileText} title={t('documents.library.missing')}>{t('documents.library.missingBody')}</EmptyState></Panel>
      </div>
    )
  }
  return (
    <div className="space-y-6">
      <PageHeader
        title={docs.data ? t('documents.library.verdict', { count: docs.data.length }) : t('nav.documents')}
        meta={<span>{t('documents.library.lead')}</span>}
      />
      <div className="grid gap-6 lg:grid-cols-2">
        {canUpload && (
          <Panel className="p-5">
            <Section title={t('documents.library.uploadTitle')} description={t('documents.library.uploadBody')}>
              <Uploader path="/api/library/documents" onUploaded={() => qc.invalidateQueries({ queryKey: ['library'] })} />
            </Section>
          </Panel>
        )}
        <Panel className="p-5">
          <Section title={t('documents.search.title')} description={t('documents.search.libraryHint')}>
            <DocSearch />
          </Section>
        </Panel>
      </div>
      <Panel>
        <PanelHeader title={t('documents.library.listTitle')} />
        <DocumentsTable rows={docs.data} loading={docs.isPending} error={docs.error} onRetry={() => docs.refetch()} me={me.user.id} isAdmin={isAdminRole(me.membership.role)} queryKey={['library']}
          empty={<EmptyState compact icon={FileText} title={t('documents.emptyTitle')}>{t('documents.library.emptyBody')}</EmptyState>} />
      </Panel>
    </div>
  )
}

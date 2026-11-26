import { useTranslation } from 'react-i18next'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { ShieldOff } from 'lucide-react'
import { canAuditRole, isAdminRole, useMe } from '../api/client'
import { EmptyState, LinkTabs, PageHeader, Panel } from '../components/ui'
import { useBreadcrumbs } from '../components/shell/crumbs'
import Members from './admin/Members'
import Sso from './admin/Sso'
import AuditLog from './admin/AuditLog'
import Settings from './admin/Settings'
import UsagePage from './admin/Usage'
import ModelProvider from './admin/ModelProvider'
import Integrations from './admin/Integrations'
import Reserved from './admin/Reserved'
import Ai from './admin/Ai'

const TABS = [
  { path: 'members', admin: true },
  { path: 'sso', admin: true },
  { path: 'audit', admin: false },
  { path: 'settings', admin: true },
  { path: 'usage', admin: true },
  { path: 'llm', admin: true },
  { path: 'ai', admin: true },
  { path: 'integrations', admin: true },
  { path: 'reserved', admin: true },
]

/** Organization settings. Owners and admins see every tab; auditors see the audit log only. */
export default function Admin() {
  const { t } = useTranslation()
  const me = useMe().data!
  const loc = useLocation()
  const role = me.membership.role
  const admin = isAdminRole(role)
  const tabs = TABS.filter((x) => admin || !x.admin)
  const current = TABS.find((x) => loc.pathname.startsWith(`/admin/${x.path}`))
  const label = (path: string) => t(`admin.tab.${path}`)
  const integrations = current?.path === 'integrations'
  useBreadcrumbs(integrations
    ? [{ label: t('nav.integrations') }]
    : [{ label: t('nav.settings'), to: '/admin' }, ...(current ? [{ label: label(current.path) }] : [])])
  if (!canAuditRole(role)) {
    return (
      <Panel>
        <EmptyState icon={ShieldOff} title={t('admin.denied')}>
          {t('admin.deniedBody', { org: me.org.name })}
        </EmptyState>
      </Panel>
    )
  }
  const home = admin ? 'members' : 'audit'
  return (
    <div>
      <PageHeader title={t('admin.title')} meta={<span>{t('admin.lead', { org: me.org.name })}</span>} />
      <LinkTabs label={t('admin.tabsLabel')} className="mb-5" items={tabs.map((x) => ({ to: `/admin/${x.path}`, label: label(x.path), testid: `admin-tab-${x.path}` }))} />
      <Panel className="p-6">
        <Routes>
          <Route index element={<Navigate to={home} replace />} />
          {admin && <Route path="members" element={<Members />} />}
          {admin && <Route path="sso" element={<Sso />} />}
          <Route path="audit" element={<AuditLog />} />
          {admin && <Route path="settings" element={<Settings />} />}
          {admin && <Route path="usage" element={<UsagePage />} />}
          {admin && <Route path="llm" element={<ModelProvider />} />}
          {admin && <Route path="integrations" element={<Integrations />} />}
          {admin && <Route path="reserved" element={<Reserved />} />}
        {admin && <Route path="ai" element={<Ai />} />}
          <Route path="*" element={<Navigate to={`/admin/${home}`} replace />} />
        </Routes>
      </Panel>
    </div>
  )
}

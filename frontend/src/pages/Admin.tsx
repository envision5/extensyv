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

const TABS = [
  { path: 'members', label: 'Members', admin: true },
  { path: 'sso', label: 'Sign-in & SCIM', admin: true },
  { path: 'audit', label: 'Audit log', admin: false },
  { path: 'settings', label: 'Limits', admin: true },
  { path: 'usage', label: 'Usage', admin: true },
  { path: 'llm', label: 'Model provider', admin: true },
  { path: 'integrations', label: 'Integrations', admin: true },
]

/** Organization settings. Owners and admins see every tab; auditors see the audit log only. */
export default function Admin() {
  const me = useMe().data!
  const loc = useLocation()
  const role = me.membership.role
  const admin = isAdminRole(role)
  const tabs = TABS.filter((t) => admin || !t.admin)
  const current = TABS.find((t) => loc.pathname.startsWith(`/admin/${t.path}`))
  const integrations = current?.path === 'integrations'
  useBreadcrumbs(integrations
    ? [{ label: 'Integrations' }]
    : [{ label: 'Settings', to: '/admin' }, ...(current ? [{ label: current.label }] : [])])
  if (!canAuditRole(role)) {
    return (
      <Panel>
        <EmptyState icon={ShieldOff} title="Organization settings are not available to you">
          They need the owner, admin or auditor role. Ask an owner of {me.org.name} if you need access.
        </EmptyState>
      </Panel>
    )
  }
  const home = admin ? 'members' : 'audit'
  return (
    <div>
      <PageHeader title="Organization settings" meta={<span>{me.org.name} · people, sign-in, limits, integrations and the audit trail.</span>} />
      <LinkTabs label="Settings" className="mb-5" items={tabs.map((t) => ({ to: `/admin/${t.path}`, label: t.label, testid: `admin-tab-${t.path}` }))} />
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
          <Route path="*" element={<Navigate to={`/admin/${home}`} replace />} />
        </Routes>
      </Panel>
    </div>
  )
}

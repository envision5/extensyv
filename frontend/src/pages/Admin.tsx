import { Navigate, Route, Routes } from 'react-router-dom'
import { canAuditRole, isAdminRole, useMe } from '../api/client'
import { EmptyState, PageHeader, Tabs } from '../components/ui'
import Members from './admin/Members'
import Sso from './admin/Sso'
import AuditLog from './admin/AuditLog'
import Settings from './admin/Settings'
import UsagePage from './admin/Usage'
import ModelProvider from './admin/ModelProvider'
import Integrations from './admin/Integrations'

const TABS = [
  { path: 'members', label: 'Members', admin: true },
  { path: 'sso', label: 'Single sign-on & SCIM', admin: true },
  { path: 'audit', label: 'Audit log', admin: false },
  { path: 'settings', label: 'Settings', admin: true },
  { path: 'usage', label: 'Usage', admin: true },
  { path: 'llm', label: 'Model provider', admin: true },
  { path: 'integrations', label: 'Integrations', admin: true },
]

/** Organization administration. Owners and admins see every tab; auditors see the audit log only. */
export default function Admin() {
  const me = useMe().data!
  const role = me.membership.role
  const admin = isAdminRole(role)
  if (!canAuditRole(role)) {
    return (
      <EmptyState title="Administration is not available to you">
        Organization administration needs the owner, admin or auditor role. Ask an owner of {me.org.name} if you need it.
      </EmptyState>
    )
  }
  const tabs = TABS.filter((t) => admin || !t.admin)
  const home = admin ? 'members' : 'audit'
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader eyebrow={me.org.name} title="Admin" lead="People, sign-in, limits, integrations and the audit trail for this organization." />
      <Tabs label="Admin" items={tabs.map((t) => ({ to: `/admin/${t.path}`, label: t.label, testid: `admin-tab-${t.path}` }))} />
      <div className="mt-8">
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
      </div>
    </div>
  )
}
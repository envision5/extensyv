import { NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { canAuditRole, isAdminRole, useMe } from '../api/client'
import { Empty, cn } from '../components/ui'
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
    return <Empty>Organization administration needs the owner, admin or auditor role.</Empty>
  }
  const tabs = TABS.filter((t) => admin || !t.admin)
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn('rounded-md px-3 py-1.5 text-sm font-medium', isActive ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100')
  const home = admin ? 'members' : 'audit'
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">Admin</h1>
        <p className="text-sm text-slate-500">{me.org.name}</p>
      </div>
      <nav className="flex flex-wrap gap-1" aria-label="Admin">
        {tabs.map((t) => <NavLink key={t.path} to={`/admin/${t.path}`} className={tab} data-testid={`admin-tab-${t.path}`}>{t.label}</NavLink>)}
      </nav>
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
  )
}

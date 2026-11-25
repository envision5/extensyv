import { FileText, House, Inbox, LayoutList, ChartLine, ListTodo, Plug, ScrollText, Settings, Users, type LucideIcon } from 'lucide-react'
import { canAuditRole, isAdminRole, isGuestRole } from '../../api/client'
import type { OrgRole } from '../../types'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  /** g + key */
  key?: string
  end?: boolean
  testid?: string
  badge?: 'inbox'
}

export function navFor(role: OrgRole | undefined): { primary: NavItem[]; org: NavItem[] } {
  if (isGuestRole(role)) {
    return {
      primary: [
        { to: '/meenoes', label: 'Meenoes', icon: LayoutList, key: 'm' },
        { to: '/inbox', label: 'Inbox', icon: Inbox, key: 'i', testid: 'nav-inbox', badge: 'inbox' },
      ],
      org: [],
    }
  }
  const primary: NavItem[] = [
    { to: '/', label: 'Home', icon: House, key: 'h', end: true, testid: 'nav-home' },
    { to: '/inbox', label: 'Inbox', icon: Inbox, key: 'i', testid: 'nav-inbox', badge: 'inbox' },
    { to: '/meenoes', label: 'Meenoes', icon: LayoutList, key: 'm', testid: 'nav-meenoes' },
    { to: '/action-items', label: 'Action items', icon: ListTodo, key: 'a', testid: 'nav-action-items' },
    { to: '/ledger', label: 'Ledger', icon: ScrollText, key: 'l', testid: 'nav-ledger' },
  ]
  const org: NavItem[] = [
    { to: '/people', label: 'People', icon: Users },
    { to: '/documents', label: 'Documents', icon: FileText },
  ]
  if (canAuditRole(role)) org.push({ to: '/insights', label: 'Insights', icon: ChartLine })
  if (isAdminRole(role)) org.push({ to: '/admin/integrations', label: 'Integrations', icon: Plug, end: true })
  if (canAuditRole(role)) org.push({ to: '/admin', label: 'Settings', icon: Settings, testid: 'nav-settings' })
  return { primary, org }
}

import { FileText, House, Inbox, LayoutList, ChartLine, ListTodo, Plug, ScrollText, Settings, Users, type LucideIcon } from 'lucide-react'
import i18n from '../../i18n'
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

/** The sidebar for a role. Labels follow the active language (callers re-render on languageChanged). */
export function navFor(role: OrgRole | undefined): { primary: NavItem[]; org: NavItem[] } {
  const l = (k: string) => i18n.t(`nav.${k}`)
  if (isGuestRole(role)) {
    return {
      primary: [
        { to: '/extensyvs', label: l('extensyvs'), icon: LayoutList, key: 'm', testid: 'nav-extensyvs' },
        { to: '/inbox', label: l('inbox'), icon: Inbox, key: 'i', testid: 'nav-inbox', badge: 'inbox' },
      ],
      org: [],
    }
  }
  const primary: NavItem[] = [
    { to: '/', label: l('home'), icon: House, key: 'h', end: true, testid: 'nav-home' },
    { to: '/inbox', label: l('inbox'), icon: Inbox, key: 'i', testid: 'nav-inbox', badge: 'inbox' },
    { to: '/extensyvs', label: l('extensyvs'), icon: LayoutList, key: 'm', testid: 'nav-extensyvs' },
    { to: '/action-items', label: l('actionItems'), icon: ListTodo, key: 'a', testid: 'nav-action-items' },
    { to: '/ledger', label: l('ledger'), icon: ScrollText, key: 'l', testid: 'nav-ledger' },
  ]
  const org: NavItem[] = [
    { to: '/people', label: l('people'), icon: Users, testid: 'nav-people' },
    { to: '/documents', label: l('documents'), icon: FileText, testid: 'nav-documents' },
    { to: '/insights', label: l('insights'), icon: ChartLine, testid: 'nav-insights' },
  ]
  if (isAdminRole(role)) org.push({ to: '/admin/integrations', label: l('integrations'), icon: Plug, end: true, testid: 'nav-integrations' })
  if (canAuditRole(role)) org.push({ to: '/admin', label: l('settings'), icon: Settings, testid: 'nav-settings' })
  return { primary, org }
}

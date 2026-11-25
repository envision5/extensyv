import { useEffect, useRef } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import {
  Check, ChevronsUpDown, Keyboard, LifeBuoy, LogOut, Monitor, Moon, Rows3, Rows4, Settings, Sun, UserRound,
} from 'lucide-react'
import { api, browser, canAuditRole } from '../../api/client'
import { useInboxCount, useTimeReturned } from '../../api/queries'
import type { Me } from '../../types'
import { num } from '../../lib/format'
import { setDensity, setTheme, useDensity, useTheme, type Density, type Theme } from '../../lib/theme'
import {
  Avatar, Count, Menu, MenuContent, MenuItem, MenuLabel, MenuRadioGroup, MenuRadioItem, MenuSeparator, MenuTrigger,
  Sparkline, Tooltip, Wordmark, cn, useToast,
} from '../ui'
import { navFor, type NavItem } from './nav'

const ROLE_LABEL: Record<string, string> = { owner: 'Owner', admin: 'Admin', member: 'Member', auditor: 'Auditor', guest: 'Guest' }

function isActive(item: NavItem, path: string): boolean {
  if (item.end) return path === item.to
  if (item.to === '/admin') return path.startsWith('/admin') && !path.startsWith('/admin/integrations')
  if (item.to === '/meenoes') return path === '/meenoes' || (path.startsWith('/meenoes/'))
  return path === item.to || path.startsWith(`${item.to}/`)
}

/* ---------------------------------------------------------------- workspace switcher */

function WorkspaceSwitcher({ me, rail }: { me: Me; rail: boolean }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const toast = useToast()
  const switchOrg = useMutation({
    mutationFn: api.switchOrg,
    onSuccess: () => { nav('/'); qc.invalidateQueries() },
    onError: (e) => toast((e as Error).message, 'danger'),
  })
  const tile = (
    <span aria-hidden className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-inverse text-xs font-semibold text-on-inverse">
      {me.org.name.slice(0, 1).toUpperCase()}
    </span>
  )
  return (
    <Menu>
      <MenuTrigger
        data-testid="org-switcher"
        className={cn('flex h-10 w-full min-w-0 items-center gap-2.5 rounded-md px-2 text-left hover:bg-hover data-[state=open]:bg-hover', rail && 'justify-center px-0')}
        aria-label={`Organization: ${me.org.name}. Switch organization`}
      >
        {tile}
        {!rail && (
          <>
            <span className="min-w-0 flex-1 leading-tight">
              <span className="block truncate text-base font-medium text-fg">{me.org.name}</span>
              <span className="block truncate text-xs text-muted">{ROLE_LABEL[me.membership.role]}</span>
            </span>
            <ChevronsUpDown aria-hidden className="h-4 w-4 shrink-0 text-faint" strokeWidth={1.5} />
          </>
        )}
      </MenuTrigger>
      <MenuContent align="start" className="w-64">
        <MenuLabel>Organizations</MenuLabel>
        {me.orgs.map((o) => (
          <MenuItem key={o.id} disabled={switchOrg.isPending} onSelect={() => { if (o.id !== me.org.id) switchOrg.mutate(o.id) }}>
            <span aria-hidden className="inline-flex h-5 w-5 items-center justify-center rounded-sm bg-subtle text-[10px] font-semibold text-muted">{o.name.slice(0, 1)}</span>
            <span className="min-w-0 flex-1 truncate">{o.name}</span>
            <span className="text-xs text-muted">{ROLE_LABEL[o.role] ?? o.role}</span>
            {o.id === me.org.id && <Check aria-label="Current" className="h-4 w-4 text-fg" strokeWidth={1.75} />}
          </MenuItem>
        ))}
        {me.orgs.length === 0 && <MenuItem disabled>{me.org.name}</MenuItem>}
      </MenuContent>
    </Menu>
  )
}

/* ---------------------------------------------------------------- user menu */

const THEMES: { value: Theme; label: string; Icon: typeof Sun }[] = [
  { value: 'system', label: 'System', Icon: Monitor },
  { value: 'light', label: 'Light', Icon: Sun },
  { value: 'dark', label: 'Dark', Icon: Moon },
]

export function UserMenu({ me, rail, onShortcuts }: { me: Me; rail: boolean; onShortcuts: () => void }) {
  const theme = useTheme()
  const density = useDensity()
  const toast = useToast()
  const signOut = useMutation({
    mutationFn: api.logout,
    // a full page load drops every cached query and the socket along with the session
    onSuccess: (r) => browser.go(r.logout_url ?? '/login'),
    onError: (e) => toast((e as Error).message, 'danger'),
  })
  return (
    <Menu>
      <MenuTrigger
        data-testid="user-menu"
        className={cn('flex h-11 w-full min-w-0 items-center gap-2.5 rounded-md px-2 text-left hover:bg-hover data-[state=open]:bg-hover', rail && 'justify-center px-0')}
      >
        <Avatar name={me.user.name} size="md" tooltip={false} />
        <span className={cn('min-w-0 flex-1 leading-tight', rail && 'sr-only')}>
          <span className="block truncate text-base font-medium text-fg" data-testid="current-user">{me.user.name}</span>
          <span className="block truncate text-xs text-muted">{me.user.email ?? me.user.title}</span>
        </span>
        {!rail && <ChevronsUpDown aria-hidden className="h-4 w-4 shrink-0 text-faint" strokeWidth={1.5} />}
      </MenuTrigger>
      <MenuContent side={rail ? 'right' : 'top'} align="start" className="w-64">
        <div className="px-2 pt-1.5 pb-2">
          <div className="truncate text-base font-medium text-fg">{me.user.name}</div>
          <div className="truncate text-xs text-muted">{me.user.email}</div>
        </div>
        <MenuSeparator />
        <MenuItem asChild>
          <Link to="/account"><UserRound aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Profile and account</Link>
        </MenuItem>
        {canAuditRole(me.membership.role) && (
          <MenuItem asChild>
            <Link to="/admin" data-testid="nav-admin"><Settings aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Organization settings</Link>
          </MenuItem>
        )}
        <MenuItem onSelect={onShortcuts}>
          <Keyboard aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Keyboard shortcuts
          <span className="ml-auto font-mono text-xs text-faint">?</span>
        </MenuItem>
        <MenuSeparator />
        <MenuLabel>Theme</MenuLabel>
        <MenuRadioGroup value={theme} onValueChange={(v) => setTheme(v as Theme)}>
          {THEMES.map(({ value, label, Icon }) => (
            <MenuRadioItem key={value} value={value} data-testid={`theme-${value}`} onSelect={(e) => e.preventDefault()}>
              <Icon aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{label}
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
        <MenuLabel>Density</MenuLabel>
        <MenuRadioGroup value={density} onValueChange={(v) => setDensity(v as Density)}>
          <MenuRadioItem value="comfortable" data-testid="density-comfortable" onSelect={(e) => e.preventDefault()}>
            <Rows3 aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Comfortable
          </MenuRadioItem>
          <MenuRadioItem value="compact" data-testid="density-compact" onSelect={(e) => e.preventDefault()}>
            <Rows4 aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />Compact
          </MenuRadioItem>
        </MenuRadioGroup>
        <MenuSeparator />
        <MenuItem data-testid="sign-out" disabled={signOut.isPending} onSelect={(e) => { e.preventDefault(); signOut.mutate() }}>
          <LogOut aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />{signOut.isPending ? 'Signing out…' : 'Sign out'}
        </MenuItem>
      </MenuContent>
    </Menu>
  )
}

/* ---------------------------------------------------------------- time returned (signature) */

function TimeReturned({ rail }: { rail: boolean }) {
  const t = useTimeReturned()
  if (!t) return null
  const hours = num(t.thisMonth, { maximumFractionDigits: 1 })
  const label = `${hours} h returned this month${t.lastMonth != null ? `, ${num(t.lastMonth, { maximumFractionDigits: 1 })} h last month` : ''}`
  if (rail) {
    return (
      <Tooltip content={label} side="right">
        <div className="mx-auto mb-1 flex h-8 w-8 items-center justify-center rounded-md text-xs font-semibold text-fg tabular-nums" aria-label={label} role="img">
          {Math.round(t.thisMonth)}h
        </div>
      </Tooltip>
    )
  }
  return (
    <div className="mx-2 mb-2 rounded-md border border-border bg-panel px-3 py-2.5" data-testid="time-returned">
      <div className="flex items-end justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-baseline gap-1">
            <span className="text-lg font-semibold text-fg tabular-nums">{hours}</span>
            <span className="text-sm text-muted">h</span>
          </div>
          <div className="text-xs text-muted">returned this month</div>
        </div>
        <Sparkline values={t.series} width={64} height={22} className="mb-1 text-muted" label={`Hours returned by month: ${t.series.join(', ')}`} />
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- sidebar */

function NavRow({ item, rail, path, count }: { item: NavItem; rail: boolean; path: string; count?: number }) {
  const active = isActive(item, path)
  const Icon = item.icon
  const link = (
    <Link
      to={item.to} data-testid={item.testid} aria-current={active ? 'page' : undefined}
      className={cn(
        'group relative flex h-8 items-center gap-2.5 rounded-md px-2 text-base transition-colors pointer-coarse:h-11',
        active ? 'bg-selected font-medium text-fg' : 'text-muted hover:bg-hover hover:text-fg',
        rail && 'justify-center px-0',
      )}
    >
      {active && <span aria-hidden className="absolute top-1.5 bottom-1.5 -left-2 w-[2px] rounded-full bg-accent" />}
      <Icon aria-hidden className={cn('h-4 w-4 shrink-0', active ? 'text-fg' : 'text-muted group-hover:text-fg')} strokeWidth={1.5} />
      {!rail && <span className="min-w-0 flex-1 truncate">{item.label}</span>}
      {!rail && count != null && count > 0 && (
        <span data-testid={item.badge === 'inbox' ? 'inbox-count' : undefined}><Count strong>{count}</Count></span>
      )}
      {rail && count != null && count > 0 && <span aria-hidden className="absolute top-1 right-2 h-1.5 w-1.5 rounded-full bg-fg" />}
      {count != null && count > 0 && <span className="sr-only">, {count} waiting</span>}
    </Link>
  )
  return <li>{rail ? <Tooltip content={item.label} side="right">{link}</Tooltip> : link}</li>
}

export default function Sidebar({ me, rail, mobileOpen, onClose, onShortcuts }: {
  me: Me; rail: boolean; mobileOpen: boolean; onClose: () => void; onShortcuts: () => void
}) {
  const { pathname } = useLocation()
  const inbox = useInboxCount()
  const { primary, org } = navFor(me.membership.role)
  const ref = useRef<HTMLElement>(null)
  // the drawer under 1024px: focus moves in when it opens, Escape closes it
  useEffect(() => {
    if (!mobileOpen) return
    ref.current?.querySelector<HTMLElement>('a,button')?.focus()
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [mobileOpen, onClose])
  return (
    <>
      {mobileOpen && <div aria-hidden className="fixed inset-0 z-30 bg-[var(--scrim)] lg:hidden" onClick={onClose} />}
      <aside
        ref={ref} id="sidebar" aria-label="Sidebar"
        className={cn(
          'flex h-full shrink-0 flex-col border-r border-border bg-sidebar transition-[width,transform] duration-150',
          // drawer under lg, static column from lg
          'fixed inset-y-0 left-0 z-40 w-[248px] lg:static lg:z-auto lg:translate-x-0',
          mobileOpen ? 'translate-x-0 shadow-pop' : 'max-lg:invisible max-lg:-translate-x-full',
          rail ? 'lg:w-14' : 'lg:w-[248px]',
        )}
      >
        <div className={cn('flex h-12 shrink-0 items-center px-3', rail && 'lg:justify-center lg:px-2')}>
          <Link to={me.membership.role === 'guest' ? '/meenoes' : '/'} aria-label="Meenoe home" className="inline-flex h-8 items-center rounded-sm px-1">
            {rail ? <span className="hidden font-serif text-[20px] leading-none font-medium text-fg lg:inline">M</span> : null}
            <Wordmark size="sm" className={cn(rail && 'lg:hidden')} />
          </Link>
        </div>
        <div className={cn('px-2 pb-2', rail && 'lg:px-1.5')}>
          <WorkspaceSwitcher me={me} rail={rail} />
        </div>
        <nav aria-label="Main" className={cn('min-h-0 flex-1 overflow-y-auto px-2 pt-1', rail && 'lg:px-1.5')}>
          <ul className="space-y-0.5">
            {primary.map((item) => <NavRow key={item.to} item={item} rail={rail} path={pathname} count={item.badge === 'inbox' ? inbox : undefined} />)}
          </ul>
          {org.length > 0 && (
            <>
              {rail
                ? <div aria-hidden className="mx-2 my-3 h-px bg-border" />
                : <h2 className="mt-6 mb-1 px-2 text-xs font-medium text-faint">Organization</h2>}
              <ul className="space-y-0.5" aria-label={rail ? 'Organization' : undefined}>
                {org.map((item) => <NavRow key={item.to} item={item} rail={rail} path={pathname} />)}
              </ul>
            </>
          )}
        </nav>
        <div className={cn('shrink-0 pt-2', rail && 'lg:px-1')}>
          <TimeReturned rail={rail} />
          <div className={cn('px-2', rail && 'lg:px-0.5')}>
            <button
              type="button" onClick={onShortcuts}
              className={cn('flex h-8 w-full items-center gap-2.5 rounded-md px-2 text-base text-muted hover:bg-hover hover:text-fg pointer-coarse:h-11', rail && 'justify-center px-0')}
            >
              <LifeBuoy aria-hidden className="h-4 w-4 shrink-0" strokeWidth={1.5} />
              <span className={cn('flex-1 text-left', rail && 'sr-only')}>Help and shortcuts</span>
              {!rail && <span className="font-mono text-xs text-faint">?</span>}
            </button>
          </div>
          <div className={cn('border-t border-border p-2', rail && 'lg:px-1')}>
            <UserMenu me={me} rail={rail} onShortcuts={onShortcuts} />
          </div>
        </div>
      </aside>
    </>
  )
}

import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, NavLink, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ChevronDown, LogOut, Menu, Monitor, Moon, Settings, Sun, User, X } from 'lucide-react'
import { ApiError, api, browser, canAuditRole, loginUrl, useMe } from './api/client'
import { useLiveStatus, useLiveUpdates, usePollWhenOffline } from './api/live'
import { Avatar, Badge, Button, ErrorNote, IconButton, Loading, Select, Wordmark, cn } from './components/ui'
import type { Me } from './types'
import { ROLE_TONE } from './lib/format'
import { setTheme, useTheme, type Theme } from './lib/theme'
import Home from './pages/Home'
import Setup from './pages/Setup'
import MeenoePage from './pages/MeenoePage'
import Mandate from './pages/Mandate'
import Room from './pages/Room'
import Inbox from './pages/Inbox'
import Ledger from './pages/Ledger'
import Login from './pages/Login'
import Account from './pages/Account'
import Admin from './pages/Admin'

const THEMES: { value: Theme; label: string; Icon: typeof Sun }[] = [
  { value: 'system', label: 'System', Icon: Monitor },
  { value: 'light', label: 'Light', Icon: Sun },
  { value: 'dark', label: 'Dark', Icon: Moon },
]
const MENU_ITEM = 'flex min-h-11 w-full items-center gap-2 rounded-md px-2 text-left text-body text-ink hover:bg-sunken focus-visible:bg-sunken'

function UserMenu({ me }: { me: Me }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const theme = useTheme()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const items = () => Array.from(panel.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([disabled])') ?? [])
  const close = (refocus = true) => { setOpen(false); if (refocus) trigger.current?.focus() }
  useEffect(() => {
    if (!open) return
    items()[0]?.focus()
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', outside)
    return () => document.removeEventListener('mousedown', outside)
  }, [open])
  const onKey = (e: ReactKeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); close() ; return }
    if (e.key === 'Tab') { setOpen(false); return }
    const list = items()
    const at = list.indexOf(document.activeElement as HTMLElement)
    const go = (i: number) => { e.preventDefault(); list[(i + list.length) % list.length]?.focus() }
    if (e.key === 'ArrowDown') go(at + 1)
    else if (e.key === 'ArrowUp') go(at - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(list.length - 1)
  }
  const switchOrg = useMutation({
    mutationFn: api.switchOrg,
    onSuccess: () => { setOpen(false); nav('/'); qc.invalidateQueries() },
  })
  const signOut = useMutation({
    mutationFn: api.logout,
    // A full page load drops every cached query and the socket along with the session.
    onSuccess: (r) => browser.go(r.logout_url ?? '/login'),
  })
  const role = me.membership.role
  return (
    <div className="relative" ref={box} onKeyDown={open ? onKey : undefined}>
      <button
        ref={trigger}
        className="flex min-h-11 items-center gap-2 rounded-md px-2 text-left hover:bg-sunken"
        aria-haspopup="menu" aria-expanded={open} aria-controls="user-menu-panel" data-testid="user-menu"
        onClick={() => setOpen(!open)}
        onKeyDown={(e) => { if (!open && (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); setOpen(true) } }}
      >
        <Avatar name={me.user.name} />
        <span className="hidden leading-tight sm:block">
          <span className="block text-caption font-semibold text-ink" data-testid="current-user">{me.user.name}</span>
          <span className="block text-micro text-muted">{me.org.name}</span>
        </span>
        <span className="sr-only sm:hidden">{me.user.name}, menu</span>
        <ChevronDown aria-hidden className={cn('h-4 w-4 text-muted transition-transform', open && 'rotate-180')} strokeWidth={1.75} />
      </button>
      {open && (
        <div
          ref={panel} id="user-menu-panel" role="menu" aria-label="Account"
          className="absolute right-0 z-30 mt-2 w-72 rounded-lg border border-rule bg-surface p-2 shadow-pop"
        >
          <div className="border-b border-rule px-2 pt-1 pb-2">
            <div className="text-body font-semibold text-ink sm:hidden">{me.user.name}</div>
            <div className="truncate text-caption text-muted">{me.user.email}</div>
            <div className="mt-1 flex items-center gap-2 text-caption text-muted">
              <span className="truncate">{me.org.name}</span>
              <Badge tone={ROLE_TONE[role]}>{role}</Badge>
            </div>
          </div>
          {me.orgs.length > 1 && (
            <div className="border-b border-rule px-2 py-2">
              <label htmlFor="org-switcher" className="mb-1 block text-micro font-semibold uppercase tracking-[0.06em] text-muted">Organization</label>
              <Select
                id="org-switcher" data-testid="org-switcher" value={me.org.id}
                disabled={switchOrg.isPending} onChange={(e) => switchOrg.mutate(e.target.value)}
              >
                {me.orgs.map((o) => <option key={o.id} value={o.id}>{o.name} ({o.role})</option>)}
              </Select>
            </div>
          )}
          <div className="py-1">
            <Link role="menuitem" to="/account" onClick={() => close(false)} className={MENU_ITEM}>
              <User aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.75} />Account
            </Link>
            {canAuditRole(role) && (
              <Link role="menuitem" to="/admin" onClick={() => close(false)} data-testid="nav-admin" className={MENU_ITEM}>
                <Settings aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.75} />Admin
              </Link>
            )}
          </div>
          <div role="group" aria-label="Theme" className="border-t border-rule px-2 py-2">
            <div className="mb-1 text-micro font-semibold uppercase tracking-[0.06em] text-muted" aria-hidden>Theme</div>
            <div className="grid grid-cols-3 gap-1">
              {THEMES.map(({ value, label, Icon }) => (
                <button
                  key={value} type="button" role="menuitemradio" aria-checked={theme === value} data-testid={`theme-${value}`}
                  onClick={() => setTheme(value)}
                  className={cn('flex min-h-11 flex-col items-center justify-center gap-1 rounded-md text-micro',
                    theme === value ? 'bg-sunken font-semibold text-ink' : 'text-muted hover:bg-sunken hover:text-ink')}
                >
                  <Icon aria-hidden className="h-4 w-4" strokeWidth={1.75} />{label}
                </button>
              ))}
            </div>
          </div>
          <div className="border-t border-rule pt-1">
            <button role="menuitem" type="button" data-testid="sign-out" disabled={signOut.isPending} onClick={() => signOut.mutate()} className={MENU_ITEM}>
              <LogOut aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.75} />Sign out
            </button>
          </div>
          <ErrorNote error={switchOrg.error ?? signOut.error} />
        </div>
      )}
    </div>
  )
}

function NavItems({ count, mobile }: { count: number; mobile?: boolean }) {
  const link = ({ isActive }: { isActive: boolean }) => cn(
    'inline-flex items-center text-body transition-colors',
    mobile
      ? cn('min-h-12 w-full border-l-2 pl-4', isActive ? 'border-accent font-semibold text-ink' : 'border-transparent text-muted')
      : cn('h-16 border-b-2 pt-[2px]', isActive ? 'border-accent font-semibold text-ink' : 'border-transparent text-muted hover:text-ink'),
  )
  // test ids only on the desktop links, so each id stays unique on the page
  return (
    <>
      <NavLink to="/" end className={link}>Meenoes</NavLink>
      <NavLink to="/inbox" className={link} data-testid={mobile ? undefined : 'nav-inbox'}>
        Inbox
        {count > 0 && (
          <span
            data-testid={mobile ? undefined : 'inbox-count'}
            className="ml-2 inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-accent px-2 text-micro font-semibold text-on-accent tabular-nums"
          >
            {count}
          </span>
        )}
        {count > 0 && <span className="sr-only"> {count === 1 ? 'card waits' : 'cards wait'} for you</span>}
      </NavLink>
      <NavLink to="/ledger" className={link}>Ledger</NavLink>
    </>
  )
}

function Header({ me }: { me: Me }) {
  const poll = usePollWhenOffline()
  const live = useLiveStatus()
  const loc = useLocation()
  const [menu, setMenu] = useState(false)
  const pending = useQuery({ queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), refetchInterval: poll })
  const count = pending.data?.length ?? 0
  useEffect(() => { setMenu(false) }, [loc.pathname])
  return (
    <header className="sticky top-0 z-20 border-b border-rule bg-paper/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center gap-4 px-4 sm:px-6 md:gap-8">
        <IconButton
          className="-ml-2 md:hidden" aria-label={menu ? 'Close navigation' : 'Open navigation'}
          aria-expanded={menu} aria-controls="mobile-nav" onClick={() => setMenu(!menu)}
        >
          {menu ? <X aria-hidden className="h-5 w-5" strokeWidth={1.75} /> : <Menu aria-hidden className="h-5 w-5" strokeWidth={1.75} />}
        </IconButton>
        <NavLink to="/" aria-label="Meenoe, all Meenoes" className="inline-flex min-h-11 items-center">
          <Wordmark />
        </NavLink>
        <nav className="hidden items-center gap-6 md:flex" aria-label="Main">
          <NavItems count={count} />
        </nav>
        <div className="ml-auto flex items-center gap-4">
          <span title={`Live updates: ${live}`} className="hidden items-center gap-2 text-caption text-muted sm:flex">
            <span aria-hidden className={cn('h-2 w-2 rounded-full', live === 'open' ? 'bg-approve' : 'bg-line')} />
            {live === 'open' ? 'Live' : 'Polling'}
          </span>
          <UserMenu me={me} />
        </div>
      </div>
      {menu && (
        <nav id="mobile-nav" aria-label="Main" className="flex flex-col border-t border-rule bg-paper pb-2 md:hidden">
          <NavItems count={count} mobile />
        </nav>
      )}
    </header>
  )
}

/** System status set like a printer's colophon: present, quiet, out of the way of the work. */
function Colophon() {
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, refetchInterval: 15000 })
  const s = system.data
  return (
    <footer className="mx-auto mt-16 w-full max-w-7xl px-4 pb-12 sm:px-6">
      <div className="flex flex-wrap gap-x-6 gap-y-2 border-t border-rule pt-4 text-caption text-muted">
        <span>Meenoe. The meeting, replaced by its record.</span>
        {s && (
          <>
            <span title={s.llm.model ?? ''}>Model <span className={s.llm.provider === 'mock' ? 'text-warn-ink' : 'text-ink'}>{s.llm.provider}</span></span>
            {s.agents && (
              <span title={s.agents.detail ?? s.agents.configured} data-testid="agents-badge">
                Agents <span className="text-ink">{s.agents.engine === 'harness' ? 'full' : 'single-call'}</span>
              </span>
            )}
            <span title={s.bus.detail}>
              Bus <span className={s.bus.connected ? 'text-ink' : 'text-warn-ink'}>{s.bus.bus}</span>
            </span>
          </>
        )}
      </div>
    </footer>
  )
}

/** The signed-in shell: loads /api/me, sends anyone without a session to the login page. */
function SignedIn() {
  const me = useMe()
  const loc = useLocation()
  useLiveUpdates(me.data ? `${me.data.user.id}:${me.data.org.id}` : null)
  if (me.isPending) {
    return <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6"><Loading /></div>
  }
  if (me.error) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return <Navigate to={loginUrl(loc.pathname + loc.search)} replace />
    }
    return (
      <div className="mx-auto max-w-lg space-y-4 px-4 py-16">
        <ErrorNote error={me.error} />
        <Button onClick={() => me.refetch()}>Try again</Button>
      </div>
    )
  }
  return (
    <div className="flex min-h-full flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-4 focus:py-2">
        Skip to content
      </a>
      <Header me={me.data} />
      <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6 sm:py-12">
        <Outlet />
      </main>
      <Colophon />
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<SignedIn />}>
        <Route path="/" element={<Home />} />
        <Route path="/meenoes/new" element={<Setup />} />
        <Route path="/meenoes/:id" element={<MeenoePage />} />
        <Route path="/meenoes/:id/mandate" element={<Mandate />} />
        <Route path="/meenoes/:id/room" element={<Room />} />
        <Route path="/meenoes/:id/ledger" element={<Ledger />} />
        <Route path="/inbox" element={<Inbox />} />
        <Route path="/ledger" element={<Ledger />} />
        <Route path="/account" element={<Account />} />
        <Route path="/admin/*" element={<Admin />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

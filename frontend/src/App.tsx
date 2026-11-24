import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, NavLink, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ApiError, api, browser, canAuditRole, loginUrl, useMe } from './api/client'
import { useLiveStatus, useLiveUpdates, usePollWhenOffline } from './api/live'
import { Badge, Button, ErrorNote, Select, cn } from './components/ui'
import type { Me } from './types'
import { ROLE_TONE } from './lib/format'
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

function UserMenu({ me }: { me: Me }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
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
    <div className="relative" ref={box}>
      <button
        className="flex items-center gap-2 rounded-lg px-2 py-1 text-left hover:bg-slate-100"
        aria-haspopup="menu" aria-expanded={open} data-testid="user-menu" onClick={() => setOpen(!open)}
      >
        <span className="leading-tight">
          <span className="block text-sm font-medium text-slate-800" data-testid="current-user">{me.user.name}</span>
          <span className="block text-xs text-slate-500">{me.org.name}</span>
        </span>
        <Badge tone={ROLE_TONE[role]}>{role}</Badge>
      </button>
      {open && (
        <div role="menu" className="absolute right-0 mt-1 w-64 space-y-1 rounded-xl bg-white p-2 text-sm shadow-lg ring-1 ring-slate-200">
          <div className="px-2 py-1 text-xs text-slate-500">{me.user.email}</div>
          {me.orgs.length > 1 && (
            <label className="block px-2 py-1">
              <span className="mb-1 block text-xs font-medium text-slate-600">Organization</span>
              <Select
                aria-label="Organization" data-testid="org-switcher" className="!py-1" value={me.org.id}
                disabled={switchOrg.isPending} onChange={(e) => switchOrg.mutate(e.target.value)}
              >
                {me.orgs.map((o) => <option key={o.id} value={o.id}>{o.name} ({o.role})</option>)}
              </Select>
            </label>
          )}
          <Link role="menuitem" to="/account" onClick={() => setOpen(false)} className="block rounded-md px-2 py-1.5 text-slate-700 hover:bg-slate-100">Account</Link>
          {canAuditRole(role) && (
            <Link role="menuitem" to="/admin" onClick={() => setOpen(false)} data-testid="nav-admin" className="block rounded-md px-2 py-1.5 text-slate-700 hover:bg-slate-100">Admin</Link>
          )}
          <button role="menuitem" data-testid="sign-out" disabled={signOut.isPending} onClick={() => signOut.mutate()}
            className="block w-full rounded-md px-2 py-1.5 text-left text-slate-700 hover:bg-slate-100">
            Sign out
          </button>
          <ErrorNote error={switchOrg.error ?? signOut.error} />
        </div>
      )}
    </div>
  )
}

function Header({ me }: { me: Me }) {
  const poll = usePollWhenOffline()
  const live = useLiveStatus()
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, refetchInterval: 15000 })
  const pending = useQuery({ queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), refetchInterval: poll })
  const count = pending.data?.length ?? 0
  const link = ({ isActive }: { isActive: boolean }) =>
    cn('rounded-md px-3 py-1.5 text-sm font-medium', isActive ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100')
  return (
    <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl items-center gap-4 px-4 py-2.5">
        <NavLink to="/" className="flex items-center gap-2 text-lg font-bold tracking-tight text-slate-900">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-600 text-sm text-white">M</span>
          Meenoe
        </NavLink>
        <nav className="flex items-center gap-1" aria-label="Main">
          <NavLink to="/" end className={link}>Meenoes</NavLink>
          <NavLink to="/inbox" className={link} data-testid="nav-inbox">
            Inbox
            {count > 0 && (
              <span data-testid="inbox-count" className="ml-1.5 rounded-full bg-amber-500 px-1.5 text-xs font-semibold text-white">{count}</span>
            )}
          </NavLink>
          <NavLink to="/ledger" className={link}>Ledger</NavLink>
        </nav>
        <div className="ml-auto flex items-center gap-3 text-xs text-slate-500">
          {system.data && (
            <>
              <Badge tone={system.data.llm.provider === 'mock' ? 'amber' : 'green'} title={system.data.llm.model ?? ''}>
                LLM: {system.data.llm.provider}
              </Badge>
              {system.data.agents && (
                <Badge tone={system.data.agents.engine === 'harness' ? 'green' : 'slate'} title={system.data.agents.detail ?? system.data.agents.configured} data-testid="agents-badge">
                  Agents: {system.data.agents.engine === 'harness' ? 'full' : 'single-call'}
                </Badge>
              )}
              <Badge tone={system.data.bus.connected && system.data.bus.bus === 'swarmchat' ? 'green' : 'slate'} title={system.data.bus.detail}>
                Bus: {system.data.bus.bus}
              </Badge>
            </>
          )}
          <span title={`Live updates: ${live}`} className="flex items-center gap-1">
            <span className={cn('h-2 w-2 rounded-full', live === 'open' ? 'bg-emerald-500' : 'bg-slate-300')} />
            {live === 'open' ? 'Live' : 'Polling'}
          </span>
          <UserMenu me={me} />
        </div>
      </div>
    </header>
  )
}

/** The signed-in shell: loads /api/me, sends anyone without a session to the login page. */
function SignedIn() {
  const me = useMe()
  const loc = useLocation()
  useLiveUpdates(me.data ? `${me.data.user.id}:${me.data.org.id}` : null)
  if (me.isPending) {
    return (
      <div className="flex min-h-full items-center justify-center p-8 text-sm text-slate-500" role="status">
        <span className="mr-2 h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-600" />
        Loading…
      </div>
    )
  }
  if (me.error) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return <Navigate to={loginUrl(loc.pathname + loc.search)} replace />
    }
    return (
      <div className="mx-auto max-w-lg space-y-3 py-16">
        <ErrorNote error={me.error} />
        <Button onClick={() => me.refetch()}>Try again</Button>
      </div>
    )
  }
  return (
    <div className="min-h-full">
      <Header me={me.data} />
      <main className="mx-auto max-w-7xl px-4 py-6">
        <Outlet />
      </main>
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

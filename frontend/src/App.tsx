import { useEffect } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { NavLink, Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import { api, setUser, useUserId } from './api/client'
import { useLiveStatus, useLiveUpdates, usePollWhenOffline } from './api/live'
import { Badge, Select, cn } from './components/ui'
import Home from './pages/Home'
import Setup from './pages/Setup'
import MeenoePage from './pages/MeenoePage'
import Mandate from './pages/Mandate'
import Room from './pages/Room'
import Inbox from './pages/Inbox'
import Ledger from './pages/Ledger'
import People from './components/People'

function Header() {
  const userId = useUserId()
  const qc = useQueryClient()
  const poll = usePollWhenOffline()
  const live = useLiveStatus()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, refetchInterval: 15000 })
  const pending = useQuery({
    queryKey: ['cards', 'pending'], queryFn: () => api.cards('pending'), enabled: !!userId, refetchInterval: poll,
  })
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
              <Badge tone={system.data.bus.connected && system.data.bus.bus === 'swarmchat' ? 'green' : 'slate'} title={system.data.bus.detail}>
                Bus: {system.data.bus.bus}
              </Badge>
            </>
          )}
          <span title={`Live updates: ${live}`} className="flex items-center gap-1">
            <span className={cn('h-2 w-2 rounded-full', live === 'open' ? 'bg-emerald-500' : 'bg-slate-300')} />
            {live === 'open' ? 'Live' : 'Polling'}
          </span>
          <label className="flex items-center gap-2">
            <span className="text-slate-500">Acting as</span>
            <Select
              aria-label="Acting as" data-testid="user-switcher" className="!w-40 !py-1"
              value={userId ?? ''}
              onChange={(e) => { setUser(e.target.value || null); qc.invalidateQueries() }}
            >
              <option value="">Choose…</option>
              {users.data?.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
            </Select>
          </label>
        </div>
      </div>
    </header>
  )
}

function Gate({ children }: { children: React.ReactNode }) {
  const userId = useUserId()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const nav = useNavigate()
  useEffect(() => {
    if (userId && users.data && !users.data.some((u) => u.id === userId)) setUser(null)
  }, [userId, users.data, nav])
  if (users.isLoading) return <p className="p-8 text-sm text-slate-500">Loading…</p>
  if (!userId || !users.data?.some((u) => u.id === userId)) {
    return (
      <div className="mx-auto max-w-lg py-16">
        <h1 className="text-2xl font-semibold text-slate-900">Who are you?</h1>
        <p className="mt-1 text-sm text-slate-500">This prototype uses a simple session: pick a person to act as. You can switch any time from the top bar.</p>
        <People onPick={(id) => setUser(id)} />
      </div>
    )
  }
  return <>{children}</>
}

export default function App() {
  useLiveUpdates()
  return (
    <div className="min-h-full">
      <Header />
      <main className="mx-auto max-w-7xl px-4 py-6">
        <Gate>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/meenoes/new" element={<Setup />} />
            <Route path="/meenoes/:id" element={<MeenoePage />} />
            <Route path="/meenoes/:id/mandate" element={<Mandate />} />
            <Route path="/meenoes/:id/room" element={<Room />} />
            <Route path="/meenoes/:id/ledger" element={<Ledger />} />
            <Route path="/inbox" element={<Inbox />} />
            <Route path="/ledger" element={<Ledger />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Gate>
      </main>
    </div>
  )
}

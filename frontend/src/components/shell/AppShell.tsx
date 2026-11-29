import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { ApiError, loginUrl, useMe } from '../../api/client'
import { useLiveUpdates } from '../../api/live'
import { setRail, useRail } from '../../lib/theme'
import { ErrorState, Skeleton, SkeletonGroup, Wordmark } from '../ui'
import { navFor } from './nav'
import Sidebar from './Sidebar'
import TopBar from './TopBar'
import CommandPalette from './CommandPalette'
import ShortcutsDialog from './ShortcutsDialog'

export function useMediaQuery(q: string): boolean {
  return useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia?.(q)
      m?.addEventListener?.('change', cb)
      return () => m?.removeEventListener?.('change', cb)
    },
    () => !!window.matchMedia?.(q).matches,
    () => true,
  )
}

/** Keys typed into a field are text, not shortcuts. */
export const isTyping = (t: EventTarget | null) => {
  const el = t as HTMLElement | null
  return !!el && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName))
}

function ShellSkeleton() {
  const { t } = useTranslation()
  return (
    <div className="flex h-full">
      <div className="hidden w-[248px] shrink-0 border-r border-border bg-sidebar p-3 lg:block">
        <Wordmark size="sm" />
      </div>
      <div className="flex-1">
        <div className="h-12 border-b border-border" />
        <SkeletonGroup className="mx-auto max-w-[1400px] space-y-3 px-8 py-8" label={t('shell.loading')}>
          <Skeleton className="h-6 w-48" />
          <Skeleton className="h-4 w-80" />
          <Skeleton className="mt-6 h-40 w-full rounded-lg" />
        </SkeletonGroup>
      </div>
    </div>
  )
}

/** The signed-in application: sidebar, top bar, command palette and global shortcuts around the routed page. */
export default function AppShell() {
  const { t } = useTranslation()
  const me = useMe()
  const loc = useLocation()
  const nav = useNavigate()
  const railPref = useRail()
  const desktop = useMediaQuery('(min-width: 1024px)')
  const [drawer, setDrawer] = useState(false)
  const [palette, setPalette] = useState(false)
  const [shortcuts, setShortcuts] = useState(false)
  const gAt = useRef(0)
  useLiveUpdates(me.data ? `${me.data.user.id}:${me.data.org.id}` : null)
  useEffect(() => { setDrawer(false) }, [loc.pathname])
  const closeDrawer = useCallback(() => setDrawer(false), [])
  const role = me.data?.membership.role

  useEffect(() => {
    const keys = new Map(navFor(role).primary.filter((i) => i.key).map((i) => [i.key!, i.to]))
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette((o) => !o); return }
      if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target) || e.defaultPrevented) return
      if (document.querySelector('[role="dialog"],[role="menu"]')) return
      if (e.key === '?') { e.preventDefault(); setShortcuts(true); return }
      if (e.key === 'g') { gAt.current = Date.now(); return }
      if (Date.now() - gAt.current < 1200 && keys.has(e.key)) {
        e.preventDefault()
        gAt.current = 0
        nav(keys.get(e.key)!)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [nav, role])

  if (me.isPending) return <ShellSkeleton />
  if (me.error) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return <Navigate to={loginUrl(loc.pathname + loc.search)} replace />
    }
    return (
      <div className="flex h-full items-center justify-center">
        <ErrorState error={me.error} title={t('shell.sessionFailed')} onRetry={() => me.refetch()} />
      </div>
    )
  }
  const rail = desktop && railPref
  return (
    <div className="flex h-full overflow-hidden">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[70] focus:rounded-md focus:bg-panel focus:px-3 focus:py-2 focus:shadow-pop">
        {t('shell.skip')}
      </a>
      <Sidebar me={me.data} rail={rail} mobileOpen={!desktop && drawer} onClose={closeDrawer} onShortcuts={() => setShortcuts(true)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          me={me.data} rail={rail} onToggleRail={() => setRail(!railPref)} navOpen={drawer}
          onOpenNav={() => setDrawer(true)} onSearch={() => setPalette(true)}
        />
        {/* relative: the scroll area must contain absolutely positioned children (every sr-only label is one), or they
          sit outside it, stretch the document, and add a second scrollbar with dead space under the app */}
      <main id="main" tabIndex={-1} className="relative min-h-0 flex-1 overflow-y-auto outline-none">
          <div className="mx-auto w-full max-w-[1440px] px-4 pt-5 pb-16 sm:px-6 lg:px-8 lg:pt-6">
            <Outlet />
          </div>
        </main>
      </div>
      <CommandPalette me={me.data} open={palette} onOpenChange={setPalette} />
      <ShortcutsDialog open={shortcuts} onClose={() => setShortcuts(false)} />
    </div>
  )
}



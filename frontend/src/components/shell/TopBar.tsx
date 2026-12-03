import { useQuery } from '@tanstack/react-query'
import { Menu as MenuIcon, PanelLeft, Plus, Search } from 'lucide-react'
import { api, canCreateRole } from '../../api/client'
import { useLiveStatus, usePollWhenOffline } from '../../api/live'
import type { Me } from '../../types'
import { Breadcrumbs, ButtonLink, IconButton, Kbd, Popover, PopoverContent, PopoverTrigger, cn } from '../ui'
import { useCurrentCrumbs } from './crumbs'
import { useTranslation } from 'react-i18next'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
export const MOD = isMac ? '⌘' : 'Ctrl'

/** Live connection and the system behind it: model, agent engine, bus. */
function Connection() {
  const { t } = useTranslation()
  const live = useLiveStatus()
  const poll = usePollWhenOffline()
  const system = useQuery({ queryKey: ['system'], queryFn: api.system, refetchInterval: 30_000 })
  const s = system.data
  const state = live === 'open'
    ? { dot: 'bg-success', label: t('shell.live'), detail: t('shell.liveDetail') }
    : live === 'connecting'
      ? { dot: 'bg-warning', label: t('shell.connecting'), detail: t('shell.connectingDetail') }
      : { dot: 'bg-faint', label: t('shell.offline'), detail: t('shell.offlineDetail', { s: poll ? poll / 1000 : 4 }) }
  return (
    <Popover>
      <PopoverTrigger
        className="inline-flex h-8 items-center gap-2 rounded-md px-2 text-sm text-muted hover:bg-hover hover:text-fg pointer-coarse:h-11"
        aria-label={t('shell.connectionAria', { state: state.label })}
      >
        <span aria-hidden className={cn('h-2 w-2 rounded-full', state.dot, live === 'connecting' && 'motion-safe:animate-pulse-dot')} />
        <span className="hidden xl:inline">{state.label}</span>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72">
        <p className="flex items-center gap-2 text-base font-medium text-fg">
          <span aria-hidden className={cn('h-2 w-2 rounded-full', state.dot)} />{state.label}
        </p>
        <p className="mt-0.5 text-sm text-muted">{state.detail}</p>
        {s && (
          <dl className="mt-3 grid grid-cols-[5rem_minmax(0,1fr)] gap-y-1.5 border-t border-border pt-3 text-sm">
            <dt className="text-muted">{t('shell.model')}</dt>
            <dd className="truncate text-fg" title={s.llm.model ?? ''}>{s.llm.provider}{s.llm.model ? <span className="text-muted"> · {s.llm.model}</span> : null}</dd>
            {s.agents && (
              <>
                <dt className="text-muted">{t('shell.agents')}</dt>
                <dd className="text-fg" data-testid="agents-badge" title={s.agents.detail ?? s.agents.configured}>{s.agents.engine === 'harness' ? t('shell.fullAgent') : t('shell.singleCall')}</dd>
              </>
            )}
            <dt className="text-muted">{t('shell.bus')}</dt>
            <dd className="truncate text-fg" title={s.bus.detail}>{s.bus.bus} · {s.bus.connected ? t('shell.connected') : t('shell.disconnected')}</dd>
            <dt className="text-muted">{t('shell.version')}</dt>
            <dd className="font-mono text-xs leading-5 text-fg">{s.version}</dd>
          </dl>
        )}
      </PopoverContent>
    </Popover>
  )
}

export default function TopBar({ me, rail, onToggleRail, onOpenNav, navOpen, onSearch }: {
  me: Me; rail: boolean; onToggleRail: () => void; onOpenNav: () => void; navOpen: boolean; onSearch: () => void
}) {
  const { t } = useTranslation()
  const crumbs = useCurrentCrumbs()
  const canCreate = canCreateRole(me.membership.role)
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border bg-bg px-2 sm:px-3">
      <IconButton className="lg:hidden" aria-label={t('shell.openNav')} aria-expanded={navOpen} aria-controls="sidebar" onClick={onOpenNav}>
        <MenuIcon aria-hidden className="h-4 w-4" strokeWidth={1.5} />
      </IconButton>
      <IconButton className="max-lg:hidden" aria-label={rail ? t('shell.expand') : t('shell.collapse')} aria-pressed={rail} onClick={onToggleRail}>
        <PanelLeft aria-hidden className="h-4 w-4" strokeWidth={1.5} />
      </IconButton>
      <span aria-hidden className="mx-1 h-4 w-px bg-border max-sm:hidden" />
      <Breadcrumbs items={crumbs} className="flex-1" />
      <button
        type="button" onClick={onSearch} aria-label={t('shell.search')} aria-keyshortcuts="Control+K Meta+K"
        className="inline-flex h-8 items-center gap-2 rounded-md border border-border bg-panel px-2.5 text-sm text-muted shadow-panel transition-colors hover:border-border-strong hover:text-fg max-md:w-8 max-md:justify-center max-md:px-0 md:w-64 pointer-coarse:h-11 max-md:pointer-coarse:w-11"
      >
        <Search aria-hidden className="h-4 w-4 shrink-0" strokeWidth={1.5} />
        <span className="flex-1 text-left max-md:hidden">{t('shell.search')}</span>
        <span className="flex gap-0.5 max-md:hidden"><Kbd>{MOD}</Kbd><Kbd>K</Kbd></span>
      </button>
      <Connection />
      {canCreate && (
        <ButtonLink to="/extensyvs/new" variant="primary" data-testid="new-extensyv" aria-label={t('shell.newExtensyv')} className="max-sm:w-8 max-sm:px-0 max-sm:pointer-coarse:w-11">
          <Plus aria-hidden className="h-4 w-4" strokeWidth={1.75} />
          <span className="max-sm:hidden">{t('shell.newExtensyv')}</span>
        </ButtonLink>
      )}
    </header>
  )
}

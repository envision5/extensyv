import { useState } from 'react'
import { Command } from 'cmdk'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Building, CornerDownLeft, Inbox, LayoutList, Plus, Rows3, SunMoon } from 'lucide-react'
import { api, canCreateRole } from '../../api/client'
import { useExtensyvs } from '../../api/queries'
import type { Me } from '../../types'
import { EXTENSYV_STATUS_LABEL } from '../../lib/format'
import { getDensity, resolvedTheme, setDensity, setTheme } from '../../lib/theme'
import { Kbd, useToast } from '../ui'
import { navFor } from './nav'

const GROUP = 'px-1 pb-1 [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-muted'
const ITEM = 'flex h-9 cursor-default items-center gap-2.5 rounded-md px-2 text-base text-fg data-[selected=true]:bg-hover data-[disabled=true]:text-faint'

/** ⌘K / Ctrl+K: jump to any Extensyv, any page, or run an action. */
export default function CommandPalette({ me, open, onOpenChange }: { me: Me; open: boolean; onOpenChange: (o: boolean) => void }) {
  const { t } = useTranslation()
  const k = (key: string) => t(`shell.palette.${key}`)
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const extensyvs = useExtensyvs()
  const [page, setPage] = useState<'root' | 'orgs'>('root')
  const [search, setSearch] = useState('')
  const { primary, org } = navFor(me.membership.role)
  const switchOrg = useMutation({
    mutationFn: api.switchOrg,
    onSuccess: () => { nav('/'); qc.invalidateQueries() },
    onError: (e) => toast((e as Error).message, 'danger'),
  })
  const close = () => { onOpenChange(false); setPage('root'); setSearch('') }
  const go = (to: string) => { close(); nav(to) }
  return (
    <Command.Dialog
      open={open}
      onOpenChange={(o) => { if (!o) close(); else onOpenChange(true) }}
      label={k('label')}
      overlayClassName="fixed inset-0 z-50 bg-[var(--scrim)]"
      contentClassName="fixed top-[14vh] left-1/2 z-50 w-[calc(100vw-24px)] max-w-xl -translate-x-1/2 overflow-hidden rounded-xl border border-border bg-raised text-fg shadow-pop animate-fade-in"
      onKeyDown={(e) => {
        if (page !== 'root' && (e.key === 'Escape' || (e.key === 'Backspace' && !search))) { e.preventDefault(); setPage('root') }
      }}
    >
      <div className="flex items-center gap-2 border-b border-border px-3">
        {page === 'orgs' && <span className="rounded-sm bg-subtle px-1.5 py-0.5 text-xs text-muted">{k('switchOrg')}</span>}
        <Command.Input
          value={search} onValueChange={setSearch} autoFocus
          placeholder={page === 'orgs' ? k('org') : k('search')}
          className="h-12 flex-1 bg-transparent text-md text-fg outline-none placeholder:text-faint sm:text-base"
        />
        <Kbd>Esc</Kbd>
      </div>
      <Command.List className="max-h-[min(60vh,420px)] overflow-y-auto py-1">
        <Command.Empty className="px-4 py-8 text-center text-sm text-muted">{k('empty')}</Command.Empty>
        {page === 'root' && (
          <>
            {extensyvs.data && extensyvs.data.length > 0 && (
              <Command.Group heading={k('extensyvs')} className={GROUP}>
                {extensyvs.data.map((m) => (
                  <Command.Item key={m.id} value={`extensyv ${m.title} ${m.objective}`} onSelect={() => go(`/extensyvs/${m.id}`)} className={ITEM}>
                    <LayoutList aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />
                    <span className="min-w-0 flex-1 truncate">{m.title}</span>
                    <span className="text-xs text-muted">{EXTENSYV_STATUS_LABEL[m.status]}</span>
                  </Command.Item>
                ))}
              </Command.Group>
            )}
            <Command.Group heading={k('pages')} className={GROUP}>
              {[...primary, ...org, { to: '/account', label: k('account'), icon: ArrowRight }].map((p) => {
                const Icon = p.icon
                return (
                  <Command.Item key={p.to} value={`page ${p.label}`} onSelect={() => go(p.to)} className={ITEM}>
                    <Icon aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />
                    <span className="flex-1">{p.label}</span>
                    {'key' in p && p.key && <span className="flex gap-0.5"><Kbd>G</Kbd><Kbd>{p.key.toUpperCase()}</Kbd></span>}
                  </Command.Item>
                )
              })}
            </Command.Group>
            <Command.Group heading={k('actions')} className={GROUP}>
              {canCreateRole(me.membership.role) && (
                <Command.Item value={`action new extensyv create ${t('shell.newExtensyv')}`} onSelect={() => go('/extensyvs/new')} className={ITEM}>
                  <Plus aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">{t('shell.newExtensyv')}</span>
                </Command.Item>
              )}
              <Command.Item value={`action open inbox ${k('openInbox')}`} onSelect={() => go('/inbox')} className={ITEM}>
                <Inbox aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">{k('openInbox')}</span>
              </Command.Item>
              <Command.Item value={`action toggle theme dark light ${k('toggleTheme')}`} onSelect={() => { setTheme(resolvedTheme() === 'dark' ? 'light' : 'dark'); close() }} className={ITEM}>
                <SunMoon aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">{k('toggleTheme')}</span>
              </Command.Item>
              <Command.Item value={`action toggle density compact comfortable ${k('toggleDensity')}`} onSelect={() => { setDensity(getDensity() === 'compact' ? 'comfortable' : 'compact'); close() }} className={ITEM}>
                <Rows3 aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">{k('toggleDensity')}</span>
              </Command.Item>
              {me.orgs.length > 1 && (
                <Command.Item value={`action switch organization ${k('switchOrg')}`} onSelect={() => { setPage('orgs'); setSearch('') }} className={ITEM}>
                  <Building aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">{k('switchOrgDots')}</span>
                </Command.Item>
              )}
            </Command.Group>
          </>
        )}
        {page === 'orgs' && (
          <Command.Group heading={t('shell.organizations')} className={GROUP}>
            {me.orgs.map((o) => (
              <Command.Item key={o.id} value={`org ${o.name}`} disabled={o.id === me.org.id} onSelect={() => { close(); switchOrg.mutate(o.id) }} className={ITEM}>
                <Building aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />
                <span className="flex-1">{o.name}</span>
                <span className="text-xs text-muted">{o.id === me.org.id ? t('shell.current') : t(`role.${o.role}`, { defaultValue: o.role })}</span>
              </Command.Item>
            ))}
          </Command.Group>
        )}
      </Command.List>
      <div className="flex items-center gap-3 border-t border-border px-3 py-2 text-xs text-muted">
        <span className="inline-flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> {k('move')}</span>
        <span className="inline-flex items-center gap-1"><Kbd><CornerDownLeft aria-hidden className="h-3 w-3" strokeWidth={1.5} /></Kbd> {k('open')}</span>
        <span className="ml-auto inline-flex items-center gap-1"><Kbd>?</Kbd> {k('allShortcuts')}</span>
      </div>
    </Command.Dialog>
  )
}

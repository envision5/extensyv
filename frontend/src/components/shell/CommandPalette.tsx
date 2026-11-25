import { useState } from 'react'
import { Command } from 'cmdk'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Building, CornerDownLeft, Inbox, LayoutList, Plus, Rows3, SunMoon } from 'lucide-react'
import { api, canCreateRole } from '../../api/client'
import { useMeenoes } from '../../api/queries'
import type { Me } from '../../types'
import { MEENOE_STATUS_LABEL } from '../../lib/format'
import { getDensity, resolvedTheme, setDensity, setTheme } from '../../lib/theme'
import { Kbd, useToast } from '../ui'
import { navFor } from './nav'

const GROUP = 'px-1 pb-1 [&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-xs [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-muted'
const ITEM = 'flex h-9 cursor-default items-center gap-2.5 rounded-md px-2 text-base text-fg data-[selected=true]:bg-hover data-[disabled=true]:text-faint'

/** ⌘K / Ctrl+K: jump to any Meenoe, any page, or run an action. */
export default function CommandPalette({ me, open, onOpenChange }: { me: Me; open: boolean; onOpenChange: (o: boolean) => void }) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const meenoes = useMeenoes()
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
      label="Command palette"
      overlayClassName="fixed inset-0 z-50 bg-[var(--scrim)]"
      contentClassName="fixed top-[14vh] left-1/2 z-50 w-[calc(100vw-24px)] max-w-xl -translate-x-1/2 overflow-hidden rounded-xl border border-border bg-raised text-fg shadow-pop animate-fade-in"
      onKeyDown={(e) => {
        if (page !== 'root' && (e.key === 'Escape' || (e.key === 'Backspace' && !search))) { e.preventDefault(); setPage('root') }
      }}
    >
      <div className="flex items-center gap-2 border-b border-border px-3">
        {page === 'orgs' && <span className="rounded-sm bg-subtle px-1.5 py-0.5 text-xs text-muted">Switch organization</span>}
        <Command.Input
          value={search} onValueChange={setSearch} autoFocus
          placeholder={page === 'orgs' ? 'Organization…' : 'Search Meenoes, pages and actions…'}
          className="h-12 flex-1 bg-transparent text-md text-fg outline-none placeholder:text-faint sm:text-base"
        />
        <Kbd>Esc</Kbd>
      </div>
      <Command.List className="max-h-[min(60vh,420px)] overflow-y-auto py-1">
        <Command.Empty className="px-4 py-8 text-center text-sm text-muted">No match. Try a Meenoe title or a page name.</Command.Empty>
        {page === 'root' && (
          <>
            {meenoes.data && meenoes.data.length > 0 && (
              <Command.Group heading="Meenoes" className={GROUP}>
                {meenoes.data.map((m) => (
                  <Command.Item key={m.id} value={`meenoe ${m.title} ${m.objective}`} onSelect={() => go(`/meenoes/${m.id}`)} className={ITEM}>
                    <LayoutList aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />
                    <span className="min-w-0 flex-1 truncate">{m.title}</span>
                    <span className="text-xs text-muted">{MEENOE_STATUS_LABEL[m.status]}</span>
                  </Command.Item>
                ))}
              </Command.Group>
            )}
            <Command.Group heading="Pages" className={GROUP}>
              {[...primary, ...org, { to: '/account', label: 'Account', icon: ArrowRight }].map((p) => {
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
            <Command.Group heading="Actions" className={GROUP}>
              {canCreateRole(me.membership.role) && (
                <Command.Item value="action new meenoe create" onSelect={() => go('/meenoes/new')} className={ITEM}>
                  <Plus aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">New Meenoe</span>
                </Command.Item>
              )}
              <Command.Item value="action open inbox" onSelect={() => go('/inbox')} className={ITEM}>
                <Inbox aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">Open inbox</span>
              </Command.Item>
              <Command.Item value="action toggle theme dark light" onSelect={() => { setTheme(resolvedTheme() === 'dark' ? 'light' : 'dark'); close() }} className={ITEM}>
                <SunMoon aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">Toggle theme</span>
              </Command.Item>
              <Command.Item value="action toggle density compact comfortable" onSelect={() => { setDensity(getDensity() === 'compact' ? 'comfortable' : 'compact'); close() }} className={ITEM}>
                <Rows3 aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">Toggle compact density</span>
              </Command.Item>
              {me.orgs.length > 1 && (
                <Command.Item value="action switch organization" onSelect={() => { setPage('orgs'); setSearch('') }} className={ITEM}>
                  <Building aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} /><span className="flex-1">Switch organization…</span>
                </Command.Item>
              )}
            </Command.Group>
          </>
        )}
        {page === 'orgs' && (
          <Command.Group heading="Organizations" className={GROUP}>
            {me.orgs.map((o) => (
              <Command.Item key={o.id} value={`org ${o.name}`} disabled={o.id === me.org.id} onSelect={() => { close(); switchOrg.mutate(o.id) }} className={ITEM}>
                <Building aria-hidden className="h-4 w-4 text-muted" strokeWidth={1.5} />
                <span className="flex-1">{o.name}</span>
                <span className="text-xs text-muted">{o.id === me.org.id ? 'Current' : o.role}</span>
              </Command.Item>
            ))}
          </Command.Group>
        )}
      </Command.List>
      <div className="flex items-center gap-3 border-t border-border px-3 py-2 text-xs text-muted">
        <span className="inline-flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> move</span>
        <span className="inline-flex items-center gap-1"><Kbd><CornerDownLeft aria-hidden className="h-3 w-3" strokeWidth={1.5} /></Kbd> open</span>
        <span className="ml-auto inline-flex items-center gap-1"><Kbd>?</Kbd> all shortcuts</span>
      </div>
    </Command.Dialog>
  )
}

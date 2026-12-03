import type { ReactNode } from 'react'
import { NavLink, useSearchParams } from 'react-router-dom'
import * as TabsPrimitive from '@radix-ui/react-tabs'
import { cn } from './cn'
import { Count } from './Badge'

export interface TabItem { value: string; label: ReactNode; count?: number; testid?: string }

const TRIGGER = cn(
  'relative -mb-px inline-flex h-9 items-center gap-1.5 border-b-2 border-transparent px-0.5 text-base text-muted transition-colors',
  'hover:text-fg data-[state=active]:border-fg data-[state=active]:font-medium data-[state=active]:text-fg pointer-coarse:h-11',
)

/** Tabs whose selection lives in the URL (?param=value), so every tab is deep-linkable and survives reload. */
export function UrlTabs({ param = 'tab', items, defaultValue, label, children, className, actions }: {
  param?: string; items: TabItem[]; defaultValue: string; label: string; className?: string; actions?: ReactNode
  children: (value: string) => ReactNode
}) {
  const [params, setParams] = useSearchParams()
  const raw = params.get(param)
  const value = items.some((t) => t.value === raw) ? raw! : defaultValue
  const change = (v: string) => {
    const next = new URLSearchParams(params)
    if (v === defaultValue) next.delete(param)
    else next.set(param, v)
    setParams(next, { replace: true })
  }
  return (
    <TabsPrimitive.Root value={value} onValueChange={change} className={className}>
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2 border-b border-border">
        <TabsPrimitive.List aria-label={label} className="scrollbar-none -mb-px flex min-w-0 gap-5 overflow-x-auto">
          {items.map((t) => (
            <TabsPrimitive.Trigger key={t.value} value={t.value} data-testid={t.testid} className={TRIGGER}>
              {t.label}
              {t.count != null && <Count>{t.count}</Count>}
            </TabsPrimitive.Trigger>
          ))}
        </TabsPrimitive.List>
        {actions && <div className="flex items-center gap-2 pb-1.5">{actions}</div>}
      </div>
      <TabsPrimitive.Content value={value} className="outline-none focus-visible:outline-none">
        {children(value)}
      </TabsPrimitive.Content>
    </TabsPrimitive.Root>
  )
}

/** Tabs that are routes (Extensyv overview / Room / Ledger, admin sections): real links, the URL is the state. */
export function LinkTabs({ label, items, className }: {
  label: string; className?: string
  items: { to: string; label: ReactNode; testid?: string; end?: boolean; count?: number }[]
}) {
  return (
    <nav aria-label={label} className={cn('border-b border-border', className)}>
      <ul className="scrollbar-none -mb-px flex gap-5 overflow-x-auto">
        {items.map((t) => (
          <li key={t.to} className="shrink-0">
            <NavLink
              to={t.to} end={t.end} data-testid={t.testid}
              className={({ isActive }) => cn(
                'inline-flex h-9 items-center gap-1.5 border-b-2 px-0.5 text-base transition-colors pointer-coarse:h-11',
                isActive ? 'border-fg font-medium text-fg' : 'border-transparent text-muted hover:text-fg',
              )}
            >
              {t.label}
              {t.count != null && <Count>{t.count}</Count>}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}

/** Tabs in the old shape ({to,label,testid}) for the admin area. */
export function Tabs({ label, items }: { label: string; items: { to: string; label: string; testid?: string }[] }) {
  return <LinkTabs label={label} items={items} />
}

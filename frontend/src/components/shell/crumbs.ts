import { useEffect, useSyncExternalStore } from 'react'
import type { Crumb } from '../ui'

/** Pages declare where they are; the top bar shows it and the document title follows. */
let crumbs: Crumb[] = []
const subs = new Set<() => void>()
const set = (c: Crumb[]) => { crumbs = c; subs.forEach((f) => f()) }
const text = (c: Crumb) => (typeof c.label === 'string' ? c.label : '')

/** Pass null when a parent layout already declared the trail. */
export function useBreadcrumbs(items: Crumb[] | null) {
  const key = items ? JSON.stringify(items.map((c) => [text(c), c.to ?? ''])) : null
  useEffect(() => {
    if (!items) return
    set(items)
    document.title = [...items].reverse().map(text).filter(Boolean).concat('Extensyv').join(' · ')
    // the key captures everything that matters about `items`
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
}

export function useCurrentCrumbs(): Crumb[] {
  return useSyncExternalStore((cb) => { subs.add(cb); return () => { subs.delete(cb) } }, () => crumbs)
}

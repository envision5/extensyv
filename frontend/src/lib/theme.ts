import { useSyncExternalStore } from 'react'

export type Theme = 'system' | 'light' | 'dark'
const KEY = 'meenoe-theme'
const subs = new Set<() => void>()

export function getTheme(): Theme {
  try {
    const v = localStorage.getItem(KEY)
    return v === 'light' || v === 'dark' ? v : 'system'
  } catch {
    return 'system'
  }
}

/** "system" leaves the choice to prefers-color-scheme (see index.css); light and dark force it with a class. */
export function applyTheme(t: Theme) {
  const root = document.documentElement
  root.classList.toggle('light', t === 'light')
  root.classList.toggle('dark', t === 'dark')
}

export function setTheme(t: Theme) {
  try {
    if (t === 'system') localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, t)
  } catch { /* private mode: the choice lasts for this page only */ }
  applyTheme(t)
  subs.forEach((f) => f())
}

export function useTheme(): Theme {
  return useSyncExternalStore((cb) => { subs.add(cb); return () => subs.delete(cb) }, getTheme, () => 'system')
}

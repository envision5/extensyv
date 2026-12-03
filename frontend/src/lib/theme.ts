import { useSyncExternalStore } from 'react'

export type Theme = 'system' | 'light' | 'dark'
export type Density = 'comfortable' | 'compact'
const KEY = 'extensyv-theme'
const DENSITY_KEY = 'extensyv-density'
const subs = new Set<() => void>()
const emit = () => subs.forEach((f) => f())
const subscribe = (cb: () => void) => { subs.add(cb); return () => { subs.delete(cb) } }

const read = (k: string) => { try { return localStorage.getItem(k) } catch { return null } }
const write = (k: string, v: string | null) => {
  try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v) } catch { /* private mode: lasts for this page */ }
}

export function getTheme(): Theme {
  const v = read(KEY)
  return v === 'light' || v === 'dark' ? v : 'system'
}

const prefersDark = () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-color-scheme: dark)').matches

/** The theme actually shown: "system" resolves through prefers-color-scheme. */
export function resolvedTheme(t: Theme = getTheme()): 'light' | 'dark' {
  return t === 'system' ? (prefersDark() ? 'dark' : 'light') : t
}

const THEME_COLOR = { light: '#F4F2EF', dark: '#131312' }

/** Sets .light or .dark on <html> (system included, so CSS has one source of truth) and the browser chrome color. */
export function applyTheme(t: Theme) {
  const root = document.documentElement
  const r = resolvedTheme(t)
  root.classList.toggle('light', r === 'light')
  root.classList.toggle('dark', r === 'dark')
  root.style.colorScheme = r
  let meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]:not([media])')
  if (!meta) {
    meta = document.createElement('meta')
    meta.name = 'theme-color'
    document.head.appendChild(meta)
  }
  meta.content = THEME_COLOR[r]
}

let watching = false
/** Follow the OS while the choice is "system". */
export function watchSystemTheme() {
  if (watching || typeof window === 'undefined' || !window.matchMedia) return
  watching = true
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => {
    if (getTheme() === 'system') { applyTheme('system'); emit() }
  })
}

export function setTheme(t: Theme) {
  write(KEY, t === 'system' ? null : t)
  applyTheme(t)
  emit()
}

export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, getTheme, () => 'system')
}

export function useResolvedTheme(): 'light' | 'dark' {
  return useSyncExternalStore(subscribe, () => resolvedTheme(), () => 'light')
}

/* ---------------------------------------------------------------- density */

export function getDensity(): Density {
  return read(DENSITY_KEY) === 'compact' ? 'compact' : 'comfortable'
}

export function applyDensity(d: Density) {
  document.documentElement.dataset.density = d
}

export function setDensity(d: Density) {
  write(DENSITY_KEY, d === 'comfortable' ? null : d)
  applyDensity(d)
  emit()
}

export function useDensity(): Density {
  return useSyncExternalStore(subscribe, getDensity, () => 'comfortable')
}

/* ---------------------------------------------------------------- sidebar */

const RAIL_KEY = 'extensyv-sidebar-rail'
export const getRail = () => read(RAIL_KEY) === '1'
export function setRail(on: boolean) {
  write(RAIL_KEY, on ? '1' : null)
  emit()
}
export function useRail(): boolean {
  return useSyncExternalStore(subscribe, getRail, () => false)
}

/* ---------------------------------------------------------------- inbox heading */

const INBOX_HEADING_KEY = 'extensyv-inbox-heading'
/** The inbox heading and its one-line description are shown unless the person hid them. */
export const getInboxHeading = () => read(INBOX_HEADING_KEY) !== 'hidden'
export function setInboxHeading(shown: boolean) {
  write(INBOX_HEADING_KEY, shown ? null : 'hidden')
  emit()
}
export function useInboxHeading(): boolean {
  return useSyncExternalStore(subscribe, getInboxHeading, () => true)
}

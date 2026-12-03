import { useSyncExternalStore } from 'react'
import type { TrustSuggestion } from '../types'

// "Apply to my next mandate": the suggestion waits in this browser until the next mandate form picks it up.
const KEY = 'extensyv-mandate-suggestions'
const subs = new Set<() => void>()
let cache: TrustSuggestion[] | null = null

function read(): TrustSuggestion[] {
  if (cache) return cache
  try { cache = JSON.parse(localStorage.getItem(KEY) ?? '[]') as TrustSuggestion[] } catch { cache = [] }
  return cache
}
function write(xs: TrustSuggestion[]) {
  cache = xs
  try { localStorage.setItem(KEY, JSON.stringify(xs)) } catch { /* private mode: lasts for this page */ }
  subs.forEach((f) => f())
}

export const queuedSuggestions = read
export function queueSuggestion(s: TrustSuggestion) {
  if (!read().some((x) => x.kind === s.kind && x.text === s.text)) write([...read(), s])
}
export function dropSuggestion(s: TrustSuggestion) {
  write(read().filter((x) => !(x.kind === s.kind && x.text === s.text)))
}
export function useQueuedSuggestions(): TrustSuggestion[] {
  return useSyncExternalStore((cb) => { subs.add(cb); return () => { subs.delete(cb) } }, read, () => [])
}

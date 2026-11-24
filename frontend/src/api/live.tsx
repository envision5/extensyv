import { useEffect, useSyncExternalStore } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { connectLive, type LiveEvent, type LiveStatus } from './ws'

let status: LiveStatus = 'closed'
const subs = new Set<() => void>()
const setStatus = (s: LiveStatus) => {
  status = s
  subs.forEach((f) => f())
}

export function useLiveStatus(): LiveStatus {
  return useSyncExternalStore(
    (cb) => {
      subs.add(cb)
      return () => subs.delete(cb)
    },
    () => status,
  )
}

/** Poll only while the socket is down; when it is up, pushes do the work. */
export function usePollWhenOffline(ms = 4000): number | false {
  return useLiveStatus() === 'open' ? false : ms
}

/** Which cached queries a pushed event makes stale. */
export function keysFor(e: LiveEvent): unknown[][] {
  const keys: unknown[][] = []
  const d = e.decision_id
  switch (e.type) {
    case 'message':
      if (d) keys.push(['messages', d], ['decision', d])
      break
    case 'decision_updated':
      keys.push(['decision', d], ['decisions'], ['meenoe', e.meenoe_id], ['meenoes'], ['cards'])
      break
    case 'card_created':
    case 'card_updated':
      keys.push(['cards'], ['decision', d])
      break
    case 'meenoe_updated':
      keys.push(['meenoes'], ['meenoe', e.meenoe_id], ['decisions'])
      break
    case 'ledger_event':
      keys.push(['ledger'])
      break
  }
  return keys
}

/** Mount once, inside the signed-in layout: opens the socket for the current session (one per user and active
 * organization) and invalidates queries on pushes. When the server says the session ended, /api/me is
 * re-checked, which sends the person to the login page. */
export function useLiveUpdates(sessionKey: string | null) {
  const qc = useQueryClient()
  useEffect(() => {
    if (!sessionKey) {
      setStatus('closed')
      return
    }
    return connectLive(
      (e) => keysFor(e).forEach((queryKey) => qc.invalidateQueries({ queryKey })),
      setStatus,
      () => qc.invalidateQueries({ queryKey: ['me'] }),
    )
  }, [sessionKey, qc])
}
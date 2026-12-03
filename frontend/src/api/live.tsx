import { useEffect, useSyncExternalStore } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { applyAgentEvent, resetWorkingAgents } from './agentWork'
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
      keys.push(['decision', d], ['decisions'], ['extensyv', e.extensyv_id], ['extensyvs'], ['cards'], ['votes', d])
      break
    // meeting formats: entries, the state chip and the outcome
    case 'format_updated':
      keys.push(['format', e.extensyv_id], ['extensyv', e.extensyv_id])
      break
    case 'outcome_ready':
    case 'outcome_updated':
      keys.push(['format', e.extensyv_id], ['outcome', e.extensyv_id], ['extensyv', e.extensyv_id], ['extensyvs'], ['action-items'])
      break
    case 'live_conversation_recommended':
    case 'live_meeting_booked':
      keys.push(['ledger'], ['format', e.extensyv_id])
      break
    case 'action_item_updated':
    case 'action_item_due':
      keys.push(['action-items'])
      break
    // polls, courses and signature requests: their list, what waits on me, the flow step that owns them, a learning outcome
    case 'followup_updated':
      keys.push(['followups', e.extensyv_id], ['my-followups'], ['flows'], ['outcome', e.extensyv_id], ['certificate'])
      break
    case 'card_created':
    case 'card_updated':
      keys.push(['cards'], ['decision', d])
      break
    case 'extensyv_updated':
      keys.push(['extensyvs'], ['extensyv', e.extensyv_id], ['decisions'])
      break
    case 'agent_working':
      // The finished message arrives as its own message event; refreshing here is a harmless backstop.
      if (e.state === 'end' && d) keys.push(['messages', d])
      break
    case 'ledger_event':
      keys.push(['ledger'])
      break
    case 'checkin_created':
    case 'checkin_updated':
    case 'checkin_answered':
      keys.push(['checkins'])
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
      resetWorkingAgents()
      setStatus('closed')
      return
    }
    return connectLive(
      (e) => {
        applyAgentEvent(e)
        keysFor(e).forEach((queryKey) => qc.invalidateQueries({ queryKey }))
      },
      (s) => {
        // While the socket is down, end events can be missed: drop the live cards rather than leave them stuck.
        if (s === 'closed') resetWorkingAgents()
        setStatus(s)
      },
      () => qc.invalidateQueries({ queryKey: ['me'] }),
    )
  }, [sessionKey, qc])
}
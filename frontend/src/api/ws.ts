import type { AgentStation, AgentStep } from '../types'

export interface LiveEvent {
  type: string
  extensyv_id?: string
  decision_id?: string
  card_id?: string
  event_type?: string
  message_id?: string
  // agent_working / agent_step
  user_id?: string
  station?: AgentStation
  state?: 'start' | 'end'
  step?: AgentStep
}

export type LiveStatus = 'connecting' | 'open' | 'closed'

/** A WebSocket (authenticated by the session cookie) that reconnects with backoff while the session lasts.
 * Returns a function that closes it for good. Close code 4401 means the session ended: no more retries. */
export function connectLive(
  onEvent: (e: LiveEvent) => void,
  onStatus: (s: LiveStatus) => void,
  onUnauthorized?: () => void,
): () => void {
  let ws: WebSocket | null = null
  let stopped = false
  let attempt = 0
  let timer: ReturnType<typeof setTimeout> | undefined

  const open = () => {
    if (stopped) return
    onStatus('connecting')
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/ws`)
    ws.onopen = () => {
      attempt = 0
      onStatus('open')
    }
    ws.onmessage = (m) => {
      try {
        const e = JSON.parse(m.data) as LiveEvent
        if (e.type !== 'pong') onEvent(e)
      } catch {
        /* ignore malformed frames */
      }
    }
    ws.onclose = (ev) => {
      onStatus('closed')
      if (stopped) return
      if (ev.code === 4401) {
        stopped = true
        onUnauthorized?.()
        return
      }
      timer = setTimeout(open, Math.min(500 * 2 ** attempt++, 8000))
    }
    ws.onerror = () => ws?.close()
  }
  open()
  return () => {
    stopped = true
    if (timer) clearTimeout(timer)
    ws?.close()
  }
}
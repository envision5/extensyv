export interface LiveEvent {
  type: string
  meenoe_id?: string
  decision_id?: string
  card_id?: string
  event_type?: string
  message_id?: string
}

export type LiveStatus = 'connecting' | 'open' | 'closed'

/** A WebSocket that reconnects with backoff. Returns a function that closes it for good. */
export function connectLive(
  userId: string,
  onEvent: (e: LiveEvent) => void,
  onStatus: (s: LiveStatus) => void,
): () => void {
  let ws: WebSocket | null = null
  let stopped = false
  let attempt = 0
  let timer: ReturnType<typeof setTimeout> | undefined

  const open = () => {
    if (stopped) return
    onStatus('connecting')
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/ws?user_id=${encodeURIComponent(userId)}`)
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
    ws.onclose = () => {
      onStatus('closed')
      if (stopped) return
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
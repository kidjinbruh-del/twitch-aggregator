/**
 * App-wide singleton WebSocket manager.
 *
 * Only ONE connection is opened for the whole application, shared by every
 * consumer (pages, hooks). Reconnects with capped exponential backoff and
 * stops when the app unmounts — no more leaking connections per page.
 */
const listeners = new Set()
let ws = null
let reconnectTimer = null
let reconnectDelay = 1000
let connected = false

function notify(event) {
  listeners.forEach((fn) => {
    try {
      fn(event)
    } catch { /* listener errors must not break the loop */ }
  })
}

export function subscribe(onEvent) {
  listeners.add(onEvent)
  ensureConnected()
  return () => {
    listeners.delete(onEvent)
    // No listeners left -> release the socket
    if (listeners.size === 0) close()
  }
}

export function isConnected() {
  return connected
}

function ensureConnected() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
  const url = `${proto}://${window.location.host}/ws`
  ws = new WebSocket(url)

  ws.onopen = () => {
    connected = true
    reconnectDelay = 1000
    notify({ type: '_ws_open' })
  }
  ws.onmessage = (e) => {
    try {
      notify(JSON.parse(e.data))
    } catch { /* ignore malformed frames */ }
  }
  ws.onclose = () => {
    connected = false
    if (listeners.size > 0) scheduleReconnect()
  }
  ws.onerror = () => ws?.close()
}

function scheduleReconnect() {
  if (reconnectTimer) return
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null
    reconnectDelay = Math.min(reconnectDelay * 2, 15000)
    ensureConnected()
  }, reconnectDelay)
}

function close() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer)
    reconnectTimer = null
  }
  if (ws) {
    // Detach handlers so onclose does not trigger a reconnect
    ws.onclose = null
    ws.onerror = null
    ws.onmessage = null
    try { ws.close() } catch { /* ignore */ }
    ws = null
  }
  connected = false
}

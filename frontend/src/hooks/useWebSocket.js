import { useEffect, useState } from 'react'
import { subscribe, isConnected } from '../services/ws'

/**
 * WebSocket hook for live updates from the backend.
 *
 * Uses the app-wide singleton connection (see services/ws.js), so mounting
 * many components/pages never opens extra sockets. Re-subscribes safely on
 * every render and unsubscribes on unmount.
 */
export function useWebSocket(onEvent) {
  const [connected, setConnected] = useState(isConnected())

  useEffect(() => {
    const handler = (event) => {
      if (event.type === '_ws_open') setConnected(true)
      else onEvent?.(event)
    }
    const unsubscribe = subscribe(handler)
    // Sync current state (socket may already be open)
    setConnected(isConnected())
    return unsubscribe
  }, [onEvent])

  return { connected }
}

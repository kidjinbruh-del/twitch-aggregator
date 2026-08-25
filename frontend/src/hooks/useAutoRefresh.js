import { useEffect, useRef } from 'react'

/**
 * Auto-refresh hook: periodic polling only.
 *
 * Live updates arrive through the shared WebSocket (useWebSocket), so this
 * hook intentionally does NOT open its own connection and does NOT reload
 * on every WS event — that caused request storms when combined with pages
 * that already listen to events.
 */
export function useAutoRefresh(load, interval = 5000) {
  const loadRef = useRef(load)
  loadRef.current = load

  useEffect(() => {
    const id = setInterval(() => {
      if (document.visibilityState === 'visible') loadRef.current?.()
    }, interval)
    return () => clearInterval(id)
  }, [interval])
}

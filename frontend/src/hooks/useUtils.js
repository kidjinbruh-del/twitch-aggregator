import { useState, useEffect, useCallback, useRef } from 'react'

/** Dark/light theme with localStorage persistence. */
export function useTheme() {
  const [theme, setTheme] = useState(() => {
    return localStorage.getItem('theme') || 'dark'
  })

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('theme', theme)
  }, [theme])

  const toggleTheme = useCallback(() => {
    setTheme((t) => (t === 'dark' ? 'light' : 'dark'))
  }, [])

  return { theme, toggleTheme }
}

/** Debounced value — useful for search inputs. */
export function useDebounce(value, delay = 300) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(t)
  }, [value, delay])
  return debounced
}

/** Format viewer count: 1234 -> 1.2K */
export function formatCount(n) {
  if (n == null) return '—'
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + 'M'
  if (n >= 1_000) return (n / 1_000).toFixed(1) + 'K'
  return String(n)
}

/** Format duration in seconds to human readable. */
export function formatDuration(seconds) {
  if (!seconds || seconds < 1) return '—'
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = Math.floor(seconds % 60)
  if (h > 0) return `${h}ч ${m}м`
  if (m > 0) return `${m}м ${s}с`
  return `${s}с`
}

/**
 * Parse a server timestamp as UTC.
 *
 * The backend stores/returns naive UTC datetimes ("2024-01-01T12:00:00")
 * without a timezone marker; without this fix browsers interpret them as
 * local time and every displayed hour is shifted by the tz offset.
 */
export function parseUtc(iso) {
  if (!iso) return null
  const s = String(iso)
  const needsZ = !/[zZ]$|[+-]\d{2}:?\d{2}$/.test(s)
  return new Date(needsZ ? `${s}Z` : s)
}

/** Format ISO timestamp to local date-time. */
export function formatDateTime(iso) {
  if (!iso) return '—'
  try {
    const d = parseUtc(iso)
    if (!d || isNaN(d.getTime())) return iso
    return d.toLocaleString('ru-RU', {
      day: '2-digit', month: '2-digit', year: 'numeric',
      hour: '2-digit', minute: '2-digit',
    })
  } catch { return iso }
}

/** Calculate uptime from started_at ISO string. */
export function formatUptime(startedAt) {
  if (!startedAt) return '—'
  try {
    const d = parseUtc(startedAt)
    const diff = Date.now() - d.getTime()
    if (isNaN(diff) || diff < 0) return '—'
    return formatDuration(Math.floor(diff / 1000))
  } catch { return '—' }
}

/** Browser notification + sound for live alerts. */
export function notifyLive(streamer) {
  // Browser notification
  if ('Notification' in window && Notification.permission === 'granted') {
    new Notification(`${streamer.display_name} в эфире!`, {
      body: `Игра: ${streamer.game || '—'} · Зрителей: ${streamer.viewers || 0}`,
      icon: streamer.avatar || undefined,
    })
  }
  // Sound
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.connect(gain)
    gain.connect(ctx.destination)
    osc.frequency.value = 880
    gain.gain.setValueAtTime(0.3, ctx.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + 0.5)
    osc.start()
    osc.stop(ctx.currentTime + 0.5)
  } catch { /* ignore */ }
}

/** Request notification permission. */
export function requestNotificationPermission() {
  if ('Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission()
  }
}
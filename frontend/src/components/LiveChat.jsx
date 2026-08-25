import { useState, useEffect, useRef, useCallback } from 'react'
import { MessageSquare, Zap } from 'lucide-react'
import { api } from '../api/client'
import { useWebSocket } from '../hooks/useWebSocket'
import { parseUtc } from '../hooks/useUtils'

const MAX_MESSAGES = 200
const HISTORY_LIMIT = 50

/** Russian description of a chat event (sub/raid/ban/...). */
export function describeChatEvent(ev) {
  const who = ev.user_display || ev.user_login || ev.target_login || ''
  switch (ev.event_type) {
    case 'sub': return `${who} оформил подписку`
    case 'resub': return `${who} продлил подписку${ev.amount ? ` — ${ev.amount} мес.` : ''}`
    case 'subgift': return `${who} подарил подписку${ev.amount > 1 ? ` ×${ev.amount}` : ''}`
    case 'raid': return `Рейд от ${who}${ev.amount ? ` — ${ev.amount} зрителей` : ''}`
    case 'unraid': return `Рейд от ${who} завершён`
    case 'bits': return `${who} отправил биты`
    case 'ritual': return `${who}: ритуал`
    case 'announcement': return `Объявление от ${who}`
    case 'ban': return `${ev.target_login || who} забанен${ev.reason ? ` — ${ev.reason}` : ''}`
    case 'timeout': return `${ev.target_login || who} таймаут ${ev.amount ? `${ev.amount}с` : ''}`.trim() + (ev.reason ? ` — ${ev.reason}` : '')
    case 'clear': return 'Модератор очистил чат'
    default: return ev.message || ev.event_type
  }
}

const EVENT_STYLES = {
  sub: 'lc-event-sub',
  resub: 'lc-event-sub',
  subgift: 'lc-event-sub',
  raid: 'lc-event-raid',
  unraid: 'lc-event-raid',
  bits: 'lc-event-bits',
  ritual: 'lc-event-bits',
  announcement: 'lc-event-announce',
  ban: 'lc-event-mod',
  timeout: 'lc-event-mod',
  clear: 'lc-event-mod',
}

function msgTime(iso) {
  const d = parseUtc(iso)
  if (!d || isNaN(d.getTime())) return ''
  return d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
}

/**
 * Real-time chat feed for one streamer.
 *
 * Loads recent history once, then appends messages and system events
 * (subs, raids, bans) pushed over the shared WebSocket. Auto-scrolls to
 * the bottom unless the reader scrolled up; a pill offers to catch up.
 */
export default function LiveChat({ streamerId, login, isLive = true, height = 420 }) {
  const [items, setItems] = useState(null)
  const [unread, setUnread] = useState(0)
  const [atBottom, setAtBottom] = useState(true)
  const boxRef = useRef(null)
  const seenIds = useRef(new Set())
  const atBottomRef = useRef(true)

  // Initial history + reset when the streamer changes
  useEffect(() => {
    seenIds.current = new Set()
    setItems(null)
    setUnread(0)
    let cancelled = false
    api.getChat(streamerId, { limit: HISTORY_LIMIT })
      .then((rows) => {
        if (cancelled) return
        const hist = rows.slice().reverse()
        hist.forEach((m) => seenIds.current.add(`m${m.id}`))
        setItems(hist)
      })
      .catch(() => !cancelled && setItems([]))
    return () => { cancelled = true }
  }, [streamerId])

  const scrollToBottom = useCallback((smooth = true) => {
    const el = boxRef.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
    setUnread(0)
  }, [])

  // Track whether the user keeps the feed pinned to the bottom
  const handleScroll = () => {
    const el = boxRef.current
    if (!el) return
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 60
    atBottomRef.current = nearBottom
    setAtBottom(nearBottom)
    if (nearBottom) setUnread(0)
  }

  useEffect(() => {
    if (atBottomRef.current) scrollToBottom(false)
  }, [items, scrollToBottom])

  // Live updates via the shared WebSocket
  useWebSocket((event) => {
    const p = event.payload || {}
    if (p.streamer_id !== streamerId) return

    if (event.type === 'chat_message') {
      if (seenIds.current.has(`m${p.id}`)) return
      seenIds.current.add(`m${p.id}`)
      setItems((prev) => {
        const next = [...(prev || []), p]
        return next.length > MAX_MESSAGES ? next.slice(-MAX_MESSAGES) : next
      })
      if (!atBottomRef.current) setUnread((u) => Math.min(u + 1, 99))
    } else if (event.type === 'chat_event') {
      if (seenIds.current.has(`e${p.id}`)) return
      seenIds.current.add(`e${p.id}`)
      setItems((prev) => {
        const next = [...(prev || []), { ...p, _kind: 'event' }]
        return next.length > MAX_MESSAGES ? next.slice(-MAX_MESSAGES) : next
      })
      if (!atBottomRef.current) setUnread((u) => Math.min(u + 1, 99))
    }
  })

  return (
    <div className="glass live-chat-panel" style={{ display: 'flex', flexDirection: 'column', height }}>
      <div className="lcp-header">
        <MessageSquare size={16} />
        <span>Чат в реальном времени</span>
        <span className={`live-dot ${isLive ? 'on' : ''}`} title={isLive ? 'Подключено к IRC' : 'Офлайн'} />
        <span className="text-xs text-muted">{login}</span>
      </div>

      <div className="lcp-body" ref={boxRef} onScroll={handleScroll}>
        {items === null ? (
          <div className="empty-state" style={{ padding: 30 }}>
            <Zap size={32} />
            <p>Загрузка чата…</p>
          </div>
        ) : items.length === 0 ? (
          <div className="empty-state" style={{ padding: 30 }}>
            <MessageSquare size={32} />
            <p>{isLive ? 'Ждём первые сообщения…' : 'Стример офлайн — чат не активен'}</p>
          </div>
        ) : (
          items.map((it) =>
            it._kind === 'event' ? (
              <div key={`e${it.id}`} className={`lc-event ${EVENT_STYLES[it.event_type] || ''}`}>
                <span className="text-xs text-muted" style={{ marginRight: 8 }}>{msgTime(it.timestamp)}</span>
                {describeChatEvent(it)}
              </div>
            ) : (
              <div key={`m${it.id}`} className="chat-msg">
                <span className="text-xs text-muted" style={{ marginRight: 8 }}>{msgTime(it.timestamp)}</span>
                <span className="cm-user" style={{ color: it.user_color || 'var(--purple)' }}>
                  {it.user_display}
                </span>
                {': '}
                <span className={`cm-text ${it.is_action ? 'cm-action' : ''}`}>
                  {it.text}
                  {it.is_command && <span className="tag lc-cmd">cmd</span>}
                </span>
              </div>
            )
          )
        )}
      </div>

      {!atBottom && items?.length > 0 && (
        <button className="lcp-catchup" onClick={() => scrollToBottom()}>
          {unread > 0 ? `Новые сообщения (${unread}) ↓` : 'Прокрутить вниз ↓'}
        </button>
      )}
    </div>
  )
}

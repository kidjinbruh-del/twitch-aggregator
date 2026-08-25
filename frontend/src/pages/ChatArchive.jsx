import { useState, useEffect, useCallback, useRef } from 'react'
import { Search, MessageSquare, User, Download, Filter, Zap, Upload } from 'lucide-react'
import { api } from '../api/client'
import { useDebounce, formatDateTime, formatCount, parseUtc } from '../hooks/useUtils'
import { TableSkeleton } from '../components/Skeleton'
import { useAutoRefresh } from '../hooks/useAutoRefresh'
import { describeChatEvent } from '../components/LiveChat'
import { useWebSocket } from '../hooks/useWebSocket'

const MAX_LIVE_MESSAGES = 200

export default function ChatArchive() {
  const [streamers, setStreamers] = useState([])
  const [selectedStreamer, setSelectedStreamer] = useState(null)
  const [query, setQuery] = useState('')
  const [userFilter, setUserFilter] = useState('')
  const [commandOnly, setCommandOnly] = useState(false)
  const [messages, setMessages] = useState(null)
  const [userStats, setUserStats] = useState(null)
  const [events, setEvents] = useState([])
  const [loading, setLoading] = useState(false)
  const [importing, setImporting] = useState(false)
  const [importMsg, setImportMsg] = useState('')
  const debouncedQuery = useDebounce(query, 400)
  const debouncedUser = useDebounce(userFilter, 400)

  // Ids seen via WS/REST so live updates never duplicate rows
  const seenIds = useRef(new Set())

  useEffect(() => {
    api.listStreamers().then(setStreamers).catch(() => {})
  }, [])

  const loadMessages = useCallback(async () => {
    if (!selectedStreamer) return
    setLoading(true)
    try {
      const params = { limit: 200 }
      if (debouncedQuery) params.search = debouncedQuery
      if (debouncedUser) params.user = debouncedUser
      if (commandOnly) params.command_only = 'true'
      const data = await api.getChat(selectedStreamer, params)
      data.forEach((m) => seenIds.current.add(`m${m.id}`))
      setMessages(data)
    } catch (err) {
      console.error(err)
    } finally {
      setLoading(false)
    }
  }, [selectedStreamer, debouncedQuery, debouncedUser, commandOnly])

  useEffect(() => { loadMessages() }, [loadMessages])
  // Safety-net refresh only; instant updates arrive over WebSocket
  useAutoRefresh(loadMessages, 15000)

  // Load user stats when streamer changes
  useEffect(() => {
    if (!selectedStreamer) return
    api.getUserStats(selectedStreamer, 20).then(setUserStats).catch(() => {})
    api.getEvents(selectedStreamer, 20).then(setEvents).catch(() => {})
  }, [selectedStreamer])

  // Real-time: append fresh messages that pass the active filters
  const matchesFilters = useCallback((m) => {
    if (selectedStreamer && m.streamer_id !== selectedStreamer) return false
    if (commandOnly && !m.is_command) return false
    if (debouncedUser && !(m.user_login || '').toLowerCase().includes(debouncedUser.toLowerCase())) return false
    if (debouncedQuery && !(m.text || '').toLowerCase().includes(debouncedQuery.toLowerCase())) return false
    return true
  }, [selectedStreamer, commandOnly, debouncedUser, debouncedQuery])

  useWebSocket((event) => {
    const p = event.payload || {}
    if (event.type === 'chat_message') {
      if (seenIds.current.has(`m${p.id}`)) return
      if (!matchesFilters(p)) return
      seenIds.current.add(`m${p.id}`)
      setMessages((prev) => {
        const next = [p, ...(prev || [])]
        return next.length > MAX_LIVE_MESSAGES ? next.slice(0, MAX_LIVE_MESSAGES) : next
      })
    } else if (event.type === 'chat_event' && p.streamer_id === selectedStreamer) {
      setEvents((prev) => {
        if (prev.some((e) => e.id === p.id)) return prev
        return [{ ...p }, ...prev].slice(0, 20)
      })
    }
  })

  // Import history from external log instances (BestLogs)
  const handleImport = async () => {
    if (!selectedStreamer || importing) return
    setImporting(true)
    setImportMsg('')
    try {
      const res = await api.importZonian(selectedStreamer, 2000)
      setImportMsg(res.message)
      await loadMessages()
    } catch (err) {
      setImportMsg(`Ошибка: ${err.message}`)
    } finally {
      setImporting(false)
      setTimeout(() => setImportMsg(''), 8000)
    }
  }

  const fmtTime = (iso) => {
    const d = parseUtc(iso)
    return d && !isNaN(d.getTime())
      ? d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
      : ''
  }

  return (
    <div className="main-content">
      <h1 className="page-title">
        <MessageSquare size={28} /> Архив чатов
      </h1>

      {/* Filters */}
      <div className="glass mb-4" style={{ padding: 20 }}>
        <div className="flex gap-3" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
          <div className="flex items-center gap-2">
            <Filter size={16} className="text-muted" />
            <select
              className="search-input"
              style={{ paddingLeft: 12, width: 'auto', minWidth: 200 }}
              value={selectedStreamer || ''}
              onChange={(e) => setSelectedStreamer(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">Все стримеры</option>
              {streamers.map((s) => (
                <option key={s.id} value={s.id}>{s.display_name}</option>
              ))}
            </select>
          </div>
          <div className="search-container" style={{ maxWidth: 300 }}>
            <Search size={18} className="search-icon" />
            <input
              className="search-input"
              placeholder="Поиск по тексту..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="search-container" style={{ maxWidth: 200 }}>
            <User size={18} className="search-icon" />
            <input
              className="search-input"
              placeholder="Фильтр по юзеру..."
              value={userFilter}
              onChange={(e) => setUserFilter(e.target.value)}
            />
          </div>
          <label className="flex items-center gap-2 text-sm cursor-pointer">
            <input type="checkbox" checked={commandOnly} onChange={(e) => setCommandOnly(e.target.checked)} />
            Только команды
          </label>
          {selectedStreamer && (
            <>
              <button className="btn btn-ghost btn-sm" onClick={handleImport} disabled={importing}>
                <Upload size={14} /> {importing ? 'Импорт…' : 'Импорт логов'}
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => api.exportChat(selectedStreamer, 'csv')}>
                <Download size={14} /> Экспорт CSV
              </button>
              {importMsg && <span className="text-xs text-dim">{importMsg}</span>}
            </>
          )}
        </div>
      </div>

      <div className="grid grid-2">
        {/* Messages */}
        <div className="glass" style={{ padding: 20, maxHeight: 600, overflowY: 'auto' }}>
          <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
            <span className="live-dot on" style={{ marginRight: 8 }} />
            Сообщения {messages ? `(${messages.length})` : ''}
          </h2>
          {loading ? (
            <TableSkeleton rows={8} />
          ) : messages && messages.length > 0 ? (
            messages.map((m) => (
              <div key={m.id} className="chat-msg">
                <span className="text-xs text-muted" style={{ marginRight: 8 }}>
                  {fmtTime(m.timestamp)}
                </span>
                <span className="cm-user" style={{ color: m.user_color || 'var(--purple)' }}>
                  {m.user_display}:
                </span>{' '}
                <span className={`cm-text ${m.is_action ? 'cm-action' : ''}`}>{m.text}</span>
                {m.is_command && <span className="tag lc-cmd">cmd</span>}
              </div>
            ))
          ) : (
            <div className="empty-state">
              <MessageSquare size={48} />
              <p>{selectedStreamer ? 'Нет сообщений' : 'Выберите стримера'}</p>
            </div>
          )}
        </div>

        {/* Right column: user stats + live events */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="glass" style={{ padding: 20, maxHeight: 340, overflowY: 'auto' }}>
            <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
              <User size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
              Топ участников
            </h2>
            {userStats && userStats.length > 0 ? (
              userStats.map((u, i) => (
                <div key={u.user_login} className="flex items-center justify-between" style={{ padding: '8px 0', borderBottom: '1px solid var(--border)' }}>
                  <div>
                    <span className="text-xs text-muted" style={{ marginRight: 8 }}>#{i + 1}</span>
                    <span className="font-bold">{u.user_display}</span>
                    <div className="text-xs text-dim">
                      {u.top_emotes?.length > 0
                        ? `Эмоции: ${u.top_emotes.map((e) => `${e.emote_name} (${e.count})`).join(', ')}`
                        : 'Нет эмоций'}
                    </div>
                  </div>
                  <span style={{ fontWeight: 700, color: 'var(--purple)' }}>{formatCount(u.message_count)}</span>
                </div>
              ))
            ) : (
              <div className="empty-state" style={{ padding: 30 }}>
                <User size={36} />
                <p>{selectedStreamer ? 'Нет данных' : 'Выберите стримера'}</p>
              </div>
            )}
          </div>

          {/* Recent channel events: subs / raids / bans */}
          <div className="glass" style={{ padding: 20, flex: 1, maxHeight: 244, overflowY: 'auto' }}>
            <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
              <Zap size={18} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
              События канала
            </h2>
            {!selectedStreamer ? (
              <div className="empty-state" style={{ padding: 20 }}><p>Выберите стримера</p></div>
            ) : events.length === 0 ? (
              <div className="empty-state" style={{ padding: 20 }}><p>Пока нет событий</p></div>
            ) : (
              events.map((ev) => (
                <div key={ev.id} className={`lc-event ${ev.event_type === 'ban' || ev.event_type === 'timeout' ? 'lc-event-mod' : 'lc-event-sub'}`}>
                  <span className="text-xs text-muted" style={{ marginRight: 8 }}>{fmtTime(ev.timestamp)}</span>
                  {describeChatEvent(ev)}
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

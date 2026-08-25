import { useState, useEffect, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { User, MessageSquare, Activity, Shield, Clock, Hash, Users, Bot, ArrowLeft, History } from 'lucide-react'
import { api } from '../api/client'
import { useWebSocket } from '../hooks/useWebSocket'
import { formatCount, formatDateTime, formatDuration } from '../hooks/useUtils'
import BotScoreBadge, { getBotColor } from '../components/BotScoreBadge'
import { LineSkeleton, TableSkeleton } from '../components/Skeleton'
import { useAutoRefresh } from '../hooks/useAutoRefresh'

export default function UserPage() {
  const { userId } = useParams()
  const [user, setUser] = useState(null)
  const [messages, setMessages] = useState(null)
  const [loading, setLoading] = useState(true)
  const [liveMessages, setLiveMessages] = useState([])
  const [nameHistory, setNameHistory] = useState(null)

  const loadUser = useCallback(async () => {
    try {
      const [u, msgs] = await Promise.all([
        api.getUser(userId),
        api.getUserMessages(userId, 100),
      ])
      setUser(u)
      setMessages(msgs)
    } catch (err) {
      console.error('UserPage load error:', err)
    } finally {
      setLoading(false)
    }
  }, [userId])

  useEffect(() => { loadUser() }, [loadUser])
  useAutoRefresh(loadUser, 5000)

  // Username history (renames are a classic bot signal) — one-time fetch
  useEffect(() => {
    api.getNameHistory(userId).then(setNameHistory).catch(() => setNameHistory({ renames: 0, history: [] }))
  }, [userId])

  // WebSocket for real-time messages from this user
  useWebSocket((event) => {
    if (event.type === 'chat_message' && event.payload?.user_id === userId) {
      setLiveMessages((prev) => [event.payload, ...prev].slice(0, 50))
    }
  })

  if (loading) {
    return (
      <div className="main-content">
        <h1 className="page-title"><User size={28} /> Профиль пользователя</h1>
        <LineSkeleton height={200} />
        <div style={{ marginTop: 16 }} />
        <LineSkeleton height={400} />
      </div>
    )
  }

  if (!user) {
    return (
      <div className="main-content">
        <div className="empty-state">
          <User size={48} />
          <p>Пользователь не найден</p>
          <Link to="/bots" className="btn btn-primary" style={{ marginTop: 12 }}>К списку пользователей</Link>
        </div>
      </div>
    )
  }

  const botColor = getBotColor(user.bot_score)
  const allMessages = [...liveMessages, ...(messages || [])]

  return (
    <div className="main-content">
      {/* Back link */}
      <Link to="/bots" style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--purple)', marginBottom: 16, fontSize: 14 }}>
        <ArrowLeft size={16} /> Назад к пользователям
      </Link>

      <h1 className="page-title">
        <User size={28} /> Профиль пользователя
      </h1>

      {/* User header card */}
      <div className="glass" style={{ padding: 24, marginBottom: 16, display: 'flex', gap: 24, flexWrap: 'wrap' }}>
        {/* Avatar */}
        <div style={{ flexShrink: 0 }}>
          {user.profile_image_url ? (
            <img
              src={user.profile_image_url}
              alt={user.display_name}
              style={{ width: 96, height: 96, borderRadius: '50%', objectFit: 'cover', border: `3px solid ${botColor}` }}
            />
          ) : (
            <div style={{
              width: 96, height: 96, borderRadius: '50%',
              background: 'var(--bg-elevated)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              border: `3px solid ${botColor}`,
            }}>
              <User size={40} />
            </div>
          )}
        </div>

        {/* Info */}
        <div style={{ flex: 1, minWidth: 250 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 8 }}>
            <h2 style={{ fontSize: 24, fontWeight: 800 }}>{user.display_name}</h2>
            <BotScoreBadge score={user.bot_score} size="lg" />
          </div>
          <div style={{ color: 'var(--text-dim)', fontSize: 14, marginBottom: 12 }}>
            @{user.login} · ID: {user.twitch_user_id}
          </div>
          {user.bio && (
            <p style={{ fontSize: 14, color: 'var(--text-dim)', marginBottom: 12 }}>{user.bio}</p>
          )}
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', fontSize: 13 }}>
            {user.account_created_at && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                <Clock size={14} /> Создан: {formatDateTime(user.account_created_at)}
              </div>
            )}
            {user.first_seen && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                <Activity size={14} /> Первое сообщение: {formatDateTime(user.first_seen)}
              </div>
            )}
            {user.last_seen && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                <Clock size={14} /> Последнее: {formatDateTime(user.last_seen)}
              </div>
            )}
          </div>
        </div>

        {/* Stats */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, minWidth: 140 }}>
          <div className="stat-mini">
            <MessageSquare size={16} style={{ color: 'var(--purple)' }} />
            <span style={{ fontWeight: 700 }}>{formatCount(user.total_messages)}</span>
            <span className="text-dim text-sm">сообщений</span>
          </div>
          <div className="stat-mini">
            <Hash size={16} style={{ color: 'var(--green)' }} />
            <span style={{ fontWeight: 700 }}>{user.total_channels}</span>
            <span className="text-dim text-sm">каналов</span>
          </div>
          {user.user_type && (
            <div className="stat-mini">
              <Shield size={16} style={{ color: 'var(--orange)' }} />
              <span style={{ fontWeight: 700, textTransform: 'capitalize' }}>{user.user_type}</span>
            </div>
          )}
        </div>
      </div>

      {/* Bot analysis reasons */}
      {user.bot_reasons && user.bot_reasons !== '[]' && (
        <div className="glass" style={{ padding: 20, marginBottom: 16 }}>
          <h3 style={{ fontSize: 16, fontWeight: 700, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Bot size={18} style={{ color: botColor }} /> Анализ бота
          </h3>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {(() => {
              try {
                const reasons = JSON.parse(user.bot_reasons)
                return reasons.map((r, i) => (
                  <span key={i} className="bot-reason-tag" style={{
                    padding: '4px 10px',
                    borderRadius: 8,
                    background: `${botColor}15`,
                    border: `1px solid ${botColor}44`,
                    color: botColor,
                    fontSize: 13,
                  }}>
                    {r}
                  </span>
                ))
              } catch { return null }
            })()}
          </div>
        </div>
      )}

      {/* Username history (external log archives) */}
      {nameHistory && nameHistory.history?.length > 0 && (
        <div className="glass" style={{ padding: 20, marginBottom: 16, borderLeft: `4px solid ${nameHistory.renames > 1 ? 'var(--warning)' : 'var(--green)'}` }}>
          <h3 style={{ fontSize: 16, fontWeight: 700, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
            <History size={18} /> История ников
            {nameHistory.renames > 1 && (
              <span className="tag" style={{ color: 'var(--warning)' }}>переименований: {nameHistory.renames}</span>
            )}
          </h3>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {nameHistory.history.map((h, i) => (
              <div key={i} className="stat-mini" title={`Использовался с ${formatDateTime(h.first_timestamp)} по ${formatDateTime(h.last_timestamp)}`}>
                <span className="font-bold">{h.user_login}</span>
                <span className="text-xs text-muted">
                  {new Date(h.first_timestamp + 'Z').toLocaleDateString('ru-RU')} — {new Date(h.last_timestamp + 'Z').toLocaleDateString('ru-RU')}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Per-streamer activity */}
      {user.activities && user.activities.length > 0 && (
        <div className="glass" style={{ padding: 20, marginBottom: 16 }}>
          <h3 style={{ fontSize: 16, fontWeight: 700, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Users size={18} /> Активность по каналам
          </h3>
          <table className="table">
            <thead>
              <tr>
                <th>Стример</th>
                <th>Сообщений</th>
                <th>Бот</th>
                <th>Подписчик</th>
                <th>Модератор</th>
                <th>Первое</th>
                <th>Последнее</th>
              </tr>
            </thead>
            <tbody>
              {user.activities.map((a, i) => (
                <tr key={i}>
                  <td>
                    <Link to={`/streamer/${a.streamer_login}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>
                      {a.streamer_display_name}
                    </Link>
                  </td>
                  <td style={{ fontWeight: 700 }}>{a.message_count}</td>
                  <td><BotScoreBadge score={a.bot_score} /></td>
                  <td>{a.is_subscriber ? '✅' : '—'}</td>
                  <td>{a.is_moderator ? '✅' : '—'}</td>
                  <td className="text-sm text-dim">{a.first_seen ? formatDateTime(a.first_seen) : '—'}</td>
                  <td className="text-sm text-dim">{a.last_seen ? formatDateTime(a.last_seen) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Real-time + archived messages */}
      <div className="glass" style={{ padding: 20 }}>
        <h3 style={{ fontSize: 16, fontWeight: 700, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
          <MessageSquare size={18} /> Архив сообщений
          {liveMessages.length > 0 && (
            <span className="live-badge" style={{ marginLeft: 8 }}>LIVE {liveMessages.length}</span>
          )}
        </h3>
        {allMessages.length > 0 ? (
          <div className="chat-list" style={{ maxHeight: 500, overflowY: 'auto' }}>
            {allMessages.map((msg, i) => (
              <div key={`${msg.id || 'live'}-${i}`} className="chat-row" style={{
                padding: '8px 12px',
                borderBottom: '1px solid var(--glass-border)',
                display: 'flex',
                gap: 8,
                alignItems: 'flex-start',
              }}>
                <div style={{ flexShrink: 0, minWidth: 120 }}>
                  <Link to={`/streamer/${msg.streamer_login}`} style={{ color: 'var(--purple)', fontSize: 13, fontWeight: 600 }}>
                    {msg.streamer_login}
                  </Link>
                  <div className="text-sm text-dim">{msg.timestamp ? formatDateTime(msg.timestamp) : ''}</div>
                </div>
                <div style={{ flex: 1, wordBreak: 'break-word' }}>
                  {msg.is_command && <span style={{ color: 'var(--orange)', fontWeight: 700 }}>!</span>}
                  {msg.is_action && <span style={{ color: 'var(--text-dim)', fontStyle: 'italic' }}>* </span>}
                  <span style={{ color: msg.user_color || 'var(--text)' }}>{msg.text}</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty-state">
            <MessageSquare size={48} />
            <p>Нет сообщений</p>
          </div>
        )}
      </div>
    </div>
  )
}
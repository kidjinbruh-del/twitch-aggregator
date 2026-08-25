import { useState, useEffect, useCallback } from 'react'
import { Link } from 'react-router-dom'
import { Users, Radio, MessageSquare, Activity, TrendingUp, Award } from 'lucide-react'
import { api } from '../api/client'
import { useWebSocket } from '../hooks/useWebSocket'
import { formatCount, formatDuration, formatDateTime, notifyLive, requestNotificationPermission } from '../hooks/useUtils'
import StreamerCard from '../components/StreamerCard'
import { CardGridSkeleton, LineSkeleton, TableSkeleton } from '../components/Skeleton'
import { OnlineChart } from '../components/Charts'
import { describeChatEvent } from '../components/LiveChat'
import { useAutoRefresh } from '../hooks/useAutoRefresh'

const FEED_LIMIT = 40

export default function Dashboard() {
  const [streamers, setStreamers] = useState(null)
  const [stats, setStats] = useState(null)
  const [topStreams, setTopStreams] = useState(null)
  const [onlineHistory, setOnlineHistory] = useState(null)
  const [period, setPeriod] = useState('24h')
  const [toasts, setToasts] = useState([])
  const [feed, setFeed] = useState([])

  const pushFeed = useCallback((item) => {
    setFeed((prev) => {
      const next = [{ ...item, _fid: `${item.kind}-${item.id ?? Date.now()}-${Math.random().toString(36).slice(2, 7)}` }, ...prev]
      return next.slice(0, FEED_LIMIT)
    })
  }, [])

  const loadData = useCallback(async () => {
    try {
      const [s, st, ts] = await Promise.all([
        api.listStreamers(),
        api.getOverview(),
        api.getTopStreams(),
      ])
      setStreamers(s)
      setStats(st)
      setTopStreams(ts)
    } catch (err) {
      console.error('Dashboard load error:', err)
    }
  }, [])

  useEffect(() => { loadData() }, [loadData])
  // Live status arrives via WebSocket; polling is just a safety net
  useAutoRefresh(loadData, 15000)

  // Load online history for all live streamers (aggregate).
  // Depends on ids+period only, so it does NOT refetch on every poll tick;
  // a slow 60s timer keeps the chart fresh.
  const liveIdsKey = streamers?.filter((s) => s.is_live).map((s) => s.id).join(',') || ''
  useEffect(() => {
    const load = () => {
      const liveStreamers = liveIdsKey ? liveIdsKey.split(',').map(Number) : []
      if (liveStreamers.length === 0) {
        setOnlineHistory([])
        return
      }
      Promise.all(liveStreamers.slice(0, 5).map((s) => api.getOnlineHistory(s, period)))
        .then((results) => {
          // Merge by minute bucket: exact timestamps of different streamers
          // rarely align (independent poll jitter), which distorted sums.
          const merged = {}
          results.forEach((arr) => {
            arr.forEach((p) => {
              const key = String(p.timestamp).slice(0, 16) // minute precision
              if (!merged[key]) merged[key] = { timestamp: key, viewers: 0 }
              merged[key].viewers += p.viewers
            })
          })
          setOnlineHistory(Object.values(merged).sort((a, b) => (a.timestamp > b.timestamp ? 1 : -1)))
        })
        .catch(() => setOnlineHistory([]))
    }
    load()
    const id = setInterval(load, 60000)
    return () => clearInterval(id)
  }, [liveIdsKey, period])

  // WebSocket for live updates
  useWebSocket((event) => {
    if (event.type === 'stream_live') {
      const p = event.payload
      // Update streamer status
      setStreamers((prev) => prev?.map((s) =>
        s.id === p.streamer_id
          ? { ...s, is_live: true, current_viewers: p.viewers, current_game_name: p.game, current_stream_title: p.title }
          : s
      ) || prev)
      // Show toast + notification
      const toastId = Date.now()
      setToasts((prev) => [...prev, { id: toastId, ...p }])
      notifyLive(p)
      pushFeed({
        kind: 'live',
        id: p.streamer_id,
        text: `${p.display_name} вышел в эфир — ${p.game || 'без категории'}`,
        time: new Date().toISOString(),
        accent: 'var(--red)',
      })
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== toastId))
      }, 8000)
    } else if (event.type === 'stream_offline') {
      setStreamers((prev) => prev?.map((s) =>
        s.id === event.payload.streamer_id ? { ...s, is_live: false, current_viewers: 0 } : s
      ) || prev)
      pushFeed({
        kind: 'offline',
        id: `${event.payload.streamer_id}-${Date.now()}`,
        text: `${event.payload.login} завершил стрим`,
        time: new Date().toISOString(),
        accent: 'var(--text-muted)',
      })
    } else if (event.type === 'stream_update') {
      setStreamers((prev) => prev?.map((s) =>
        s.id === event.payload.streamer_id
          ? { ...s, current_viewers: event.payload.viewers, current_game_name: event.payload.game }
          : s
      ) || prev)
    } else if (event.type === 'chat_event') {
      pushFeed({
        kind: `event-${event.payload.event_type}`,
        id: event.payload.id,
        streamer: event.payload.streamer_login,
        text: describeChatEvent(event.payload),
        time: event.payload.timestamp,
        accent:
          ['ban', 'timeout'].includes(event.payload.event_type) ? 'var(--danger)'
          : ['sub', 'resub', 'subgift'].includes(event.payload.event_type) ? 'var(--success)'
          : event.payload.event_type === 'raid' ? 'var(--orange)'
          : 'var(--purple)',
      })
    }
  })

  // Request notification permission on mount
  useEffect(() => { requestNotificationPermission() }, [])

  const liveStreamers = streamers?.filter((s) => s.is_live) || []
  const offlineStreamers = streamers?.filter((s) => !s.is_live) || []

  return (
    <div className="main-content">
      <h1 className="page-title">
        <Activity size={28} /> Дашборд
      </h1>

      {/* Stats */}
      <div className="grid grid-stats mb-4">
        {stats ? (
          <>
            <div className="glass stat-card">
              <Radio size={20} style={{ color: 'var(--purple)', marginBottom: 8 }} />
              <div className="stat-value">{stats.streamers}</div>
              <div className="stat-label">Стримеров</div>
            </div>
            <div className="glass stat-card">
              <div className="live-badge" style={{ marginBottom: 8 }}>LIVE</div>
              <div className="stat-value" style={{ color: 'var(--red)' }}>{stats.live}</div>
              <div className="stat-label">В эфире</div>
            </div>
            <div className="glass stat-card">
              <TrendingUp size={20} style={{ color: 'var(--green)', marginBottom: 8 }} />
              <div className="stat-value">{stats.sessions}</div>
              <div className="stat-label">Сессий</div>
            </div>
            <div className="glass stat-card">
              <MessageSquare size={20} style={{ color: 'var(--orange)', marginBottom: 8 }} />
              <div className="stat-value">{formatCount(stats.messages)}</div>
              <div className="stat-label">Сообщений</div>
            </div>
            <div className="glass stat-card">
              <Award size={20} style={{ color: 'var(--purple-light)', marginBottom: 8 }} />
              <div className="stat-value">{formatCount(stats.events)}</div>
              <div className="stat-label">Событий</div>
            </div>
          </>
        ) : (
          Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="glass stat-card">
              <div className="skeleton" style={{ height: 32, width: 60, margin: '0 auto' }} />
              <div className="skeleton" style={{ height: 13, width: 80, margin: '4px auto 0' }} />
            </div>
          ))
        )}
      </div>

      <div className="grid grid-2 mb-4">
        {/* Online chart */}
        <div className="glass" style={{ padding: 20 }}>
          <div className="flex items-center justify-between mb-4">
            <h2 style={{ fontSize: 18, fontWeight: 700 }}>Онлайн за период</h2>
            <div className="flex gap-2">
              {['24h', '7d', '30d'].map((p) => (
                <button
                  key={p}
                  className={`btn btn-sm ${period === p ? 'btn-primary' : 'btn-ghost'}`}
                  onClick={() => setPeriod(p)}
                >
                  {p === '24h' ? '24 часа' : p === '7d' ? '7 дней' : '30 дней'}
                </button>
              ))}
            </div>
          </div>
          {onlineHistory ? (
            onlineHistory.length > 0 ? (
              <OnlineChart data={onlineHistory} height={250} />
            ) : (
              <div className="empty-state">
                <Users size={48} />
                <p>Нет данных за выбранный период</p>
              </div>
            )
          ) : (
            <LineSkeleton height={250} />
          )}
        </div>

        {/* Live activity feed (WebSocket) */}
        <div className="glass live-feed-panel">
          <div className="flex items-center gap-3 mb-4" style={{ padding: '16px 20px 0' }}>
            <span className={`live-dot on`} />
            <h2 style={{ fontSize: 18, fontWeight: 700 }}>Живая активность</h2>
            {feed.length > 0 && <span className="text-xs text-muted">{feed.length} событий</span>}
          </div>
          {feed.length === 0 ? (
            <div className="empty-state" style={{ padding: 40 }}>
              <Activity size={36} />
              <p>События появятся здесь в реальном времени</p>
            </div>
          ) : (
            <div className="feed-list">
              {feed.map((f) => (
                <div key={f._fid} className="feed-item">
                  <span className="feed-accent" style={{ background: f.accent }} />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="feed-text">{f.text}</div>
                    <div className="text-xs text-muted">
                      {f.streamer && <>#{f.streamer} · </>}
                      {new Date(f.time).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Live streamers */}
      <h2 className="mb-2" style={{ fontSize: 20, fontWeight: 700 }}>
        <span className="live-badge" style={{ marginRight: 8 }}>LIVE</span>
        Сейчас в эфире ({liveStreamers.length})
      </h2>
      <div className="grid grid-cards mb-4">
        {streamers ? (
          liveStreamers.length > 0 ? (
            liveStreamers.map((s) => <StreamerCard key={s.id} streamer={s} />)
          ) : (
            <div className="empty-state" style={{ gridColumn: '1 / -1' }}>
              <Radio size={48} />
              <p>Никто не стримит прямо сейчас</p>
            </div>
          )
        ) : (
          <CardGridSkeleton count={3} />
        )}
      </div>

      {/* Offline streamers */}
      {offlineStreamers.length > 0 && (
        <>
          <h2 className="mb-2" style={{ fontSize: 20, fontWeight: 700 }}>Офлайн ({offlineStreamers.length})</h2>
          <div className="grid grid-cards mb-4">
            {offlineStreamers.map((s) => <StreamerCard key={s.id} streamer={s} />)}
          </div>
        </>
      )}

      {/* Top streams by peak */}
      <div className="glass" style={{ padding: 20 }}>
        <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
          <Award size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
          Топ стримов по пиковому онлайну
        </h2>
        {topStreams ? (
          topStreams.length > 0 ? (
            <table className="table">
              <thead>
                <tr>
                  <th>Стример</th>
                  <th>Игра</th>
                  <th>Пик онлайн</th>
                  <th>Дата</th>
                  <th>Длительность</th>
                </tr>
              </thead>
              <tbody>
                {topStreams.map((s) => (
                  <tr key={s.session_id}>
                    <td>
                      <Link to={`/streamer/${s.login}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>
                        {s.display_name}
                      </Link>
                    </td>
                    <td>{s.game || '—'}</td>
                    <td style={{ fontWeight: 700, color: 'var(--purple)' }}>{formatCount(s.peak_viewers)}</td>
                    <td className="text-sm text-dim">{formatDateTime(s.started_at)}</td>
                    <td className="text-sm text-dim">{formatDuration(s.duration_seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="empty-state">
              <TrendingUp size={48} />
              <p>Нет данных о стримах</p>
            </div>
          )
        ) : (
          <TableSkeleton rows={5} />
        )}
      </div>

      {/* Toasts */}
      <div className="toast-container">
        {toasts.map((t) => (
          <div key={t.id} className="toast live">
            <span className="toast-dot" />
            <div>
              <div style={{ fontWeight: 700 }}>{t.display_name} в эфире!</div>
              <div className="text-sm text-dim">{t.game} · {formatCount(t.viewers)} зрителей</div>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
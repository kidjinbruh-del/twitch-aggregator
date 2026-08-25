import { useState, useEffect, useCallback, useRef } from 'react'
import { useParams, Link } from 'react-router-dom'
import {
  Users, Clock, Calendar, BarChart3, PieChart as PieIcon,
  Download, RefreshCw, ExternalLink, Gamepad2, Bot, FileText,
  MessageSquare, PenLine,
} from 'lucide-react'
import { api } from '../api/client'
import {
  formatCount, formatDuration, formatDateTime, formatUptime,
} from '../hooks/useUtils'
import { OnlineChart, PieChartCard, BarChartCard, Heatmap, ChatTimelineChart } from '../components/Charts'
import { LineSkeleton, TableSkeleton } from '../components/Skeleton'
import BotScoreBadge, { getBotColor } from '../components/BotScoreBadge'
import LiveChat from '../components/LiveChat'
import { useAutoRefresh, } from '../hooks/useAutoRefresh'
import { useWebSocket } from '../hooks/useWebSocket'
import { Eye, UserX, TriangleAlert } from 'lucide-react'

export default function StreamerPage({ onPlay }) {
  const { login } = useParams()
  const [streamer, setStreamer] = useState(null)
  const [online, setOnline] = useState(null)
  const [sessions, setSessions] = useState(null)
  const [stats, setStats] = useState(null)
  const [heatmap, setHeatmap] = useState(null)
  const [botData, setBotData] = useState(null)
  const [streamerUsers, setStreamerUsers] = useState(null)
  const [chatStats, setChatStats] = useState(null)
  const [period, setPeriod] = useState('24h')
  const [statsPeriod, setStatsPeriod] = useState('30d')
  const [chatWindow, setChatWindow] = useState(3)
  const [error, setError] = useState(null)
  const [presence, setPresence] = useState(null)
  const [presenceLive, setPresenceLive] = useState(null)
  const [anomalies, setAnomalies] = useState(null)

  // Resolve the streamer once per login; keep the id for the split refresh
  const streamerIdRef = useRef(null)
  useEffect(() => { streamerIdRef.current = null }, [login])

  // --- light refresh: streamer profile/status only ---
  const loadStatus = useCallback(async () => {
    setError(null)
    try {
      const all = await api.listStreamers()
      const s = all.find((x) => x.login === login)
      if (!s) {
        setError('Стример не найден в отслеживаемых. Добавьте его через поиск или страницу управления.')
        return
      }
      streamerIdRef.current = s.id
      setStreamer(s)
      // Tell App to play this channel (persistent mini-player)
      onPlay?.(s.login)
    } catch (err) {
      setError(err.message)
    }
  }, [login])

  // --- heavy refresh: analytics data ---
  const loadData = useCallback(async () => {
    const sid = streamerIdRef.current ?? (streamer?.id || null)
    if (!sid) return
    try {
      const [on, sess, st, hm] = await Promise.all([
        api.getOnlineHistory(sid, period),
        api.getSessions(sid, 50),
        api.getStreamerStats(sid, statsPeriod),
        api.getHeatmap(sid),
      ])
      setOnline(on)
      setSessions(sess)
      setStats(st)
      setHeatmap(hm)
    } catch { /* keep previous data on transient errors */ }
  }, [period, statsPeriod, streamer?.id])

  // --- bot & chat analytics: medium frequency ---
  const loadBotData = useCallback(async () => {
    const sid = streamerIdRef.current ?? (streamer?.id || null)
    if (!sid) return
    try {
      const [bots, users, cs] = await Promise.all([
        api.getStreamerBots(sid),
        api.getStreamerUsers(sid, false),
        api.getChatStats(sid, chatWindow),
      ])
      setBotData(bots)
      setStreamerUsers(users)
      setChatStats(cs)
    } catch { /* keep previous data */ }
  }, [chatWindow, streamer?.id])

  useEffect(() => { loadStatus() }, [loadStatus])
  useAutoRefresh(loadStatus, 10000)

  useEffect(() => {
    if (!streamer) return
    loadData()
    loadBotData()
  }, [streamer?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  // Reload online history when period changes
  useEffect(() => {
    if (!streamer) return
    api.getOnlineHistory(streamer.id, period).then(setOnline).catch(() => {})
  }, [streamer, period])

  // Reload stats when statsPeriod changes
  useEffect(() => {
    if (!streamer) return
    api.getStreamerStats(streamer.id, statsPeriod).then(setStats).catch(() => {})
  }, [streamer, statsPeriod])

  // Slow background refresh of heavy analytics (was: everything every 5s)
  useAutoRefresh(loadData, 60000)
  useAutoRefresh(loadBotData, 30000)

  // --- silent lurker presence (NAMES-based) ---
  const loadPresence = useCallback(async () => {
    try {
      const d = await api.getPresenceStats()
      setPresence((d.stats || []).find((x) => x.streamer_id === streamerIdRef.current) || null)
    } catch { /* keep previous */ }
  }, [])
  useEffect(() => { loadPresence() }, [loadPresence])
  useAutoRefresh(loadPresence, 30000)

  // Nameless botting forensics on the viewer timeseries
  const loadAnomalies = useCallback(async () => {
    if (!streamerIdRef.current) return
    try {
      setAnomalies(await api.getViewerAnomalies(streamerIdRef.current, 24))
    } catch { /* keep previous */ }
  }, [])
  useEffect(() => { loadAnomalies() }, [loadAnomalies])
  useAutoRefresh(loadAnomalies, 120000)

  // Live headcount straight from IRC NAMES snapshots
  const streamerIdNow = streamer?.id
  useWebSocket((event) => {
    if (event.type === 'presence_snapshot' && event.payload?.streamer_id === streamerIdNow) {
      setPresenceLive({ ...event.payload, ts: Date.now() })
    }
  })

  if (error) {
    return (
      <div className="main-content">
        <div className="empty-state">
          <p style={{ color: 'var(--red)' }}>{error}</p>
        </div>
      </div>
    )
  }

  if (!streamer) {
    return (
      <div className="main-content">
        <div className="skeleton" style={{ height: 120, borderRadius: 'var(--radius)', marginBottom: 20 }} />
        <LineSkeleton height={250} />
      </div>
    )
  }

  return (
    <div className="main-content">
      {/* Profile header */}
      <div className="glass mb-4" style={{ overflow: 'hidden' }}>
        {streamer.offline_image_url && (
          <div style={{ height: 120, overflow: 'hidden' }}>
            <img src={streamer.offline_image_url} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
          </div>
        )}
        <div style={{ padding: 20, display: 'flex', gap: 16, alignItems: 'center' }}>
          <img
            src={streamer.profile_image_url}
            alt={streamer.display_name}
            style={{ width: 80, height: 80, borderRadius: '50%', border: '3px solid var(--purple)', objectFit: 'cover' }}
          />
          <div style={{ flex: 1 }}>
            <div className="flex items-center gap-3">
              <h1 style={{ fontSize: 24, fontWeight: 800 }}>{streamer.display_name}</h1>
              {streamer.is_live && <span className="live-badge">LIVE</span>}
              {streamer.broadcaster_type === 'partner' && <span className="badge-partner">Партнёр</span>}
              {streamer.broadcaster_type === 'affiliate' && <span className="badge-affiliate">Аффилейт</span>}
            </div>
            {streamer.is_live ? (
              <div className="flex items-center gap-4 mt-2 text-sm text-dim">
                <span className="flex items-center gap-1"><Users size={14} /> {formatCount(streamer.current_viewers)}</span>
                <span className="flex items-center gap-1"><Gamepad2 size={14} /> {streamer.current_game_name || '—'}</span>
                <span className="flex items-center gap-1"><Clock size={14} /> {formatUptime(streamer.current_started_at)}</span>
                {streamer.current_stream_title && <span className="text-muted">· {streamer.current_stream_title}</span>}
              </div>
            ) : (
              <p className="text-sm text-dim mt-2">{streamer.description || 'Нет описания'}</p>
            )}
          </div>
          <div className="flex gap-2">
            <button className="btn btn-ghost btn-sm" onClick={() => api.pollStreamer(streamer.id).then(() => { loadStatus(); loadData(); loadBotData() })}>
              <RefreshCw size={14} /> Обновить
            </button>
            <a href={`https://www.twitch.tv/${streamer.login}`} target="_blank" rel="noopener noreferrer" className="btn btn-ghost btn-sm">
              <ExternalLink size={14} /> Twitch
            </a>
          </div>
        </div>
      </div>

      {/* Player is rendered by App.jsx (persistent) */}
      <div className="mb-4" id="player-anchor" />

      <div className="grid grid-2 mb-4">
        {/* Online chart */}
        <div className="glass" style={{ padding: 20 }}>
          <div className="flex items-center justify-between mb-4">
            <h2 style={{ fontSize: 18, fontWeight: 700 }}>
              <BarChart3 size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
              График онлайна
            </h2>
            <div className="flex gap-2">
              {['24h', '7d', '30d'].map((p) => (
                <button key={p} className={`btn btn-sm ${period === p ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setPeriod(p)}>
                  {p === '24h' ? '24 часа' : p === '7d' ? '7 дней' : '30 дней'}
                </button>
              ))}
            </div>
          </div>
          {online ? (
            online.length > 0 ? <OnlineChart data={online} height={250} /> : (
              <div className="empty-state"><Users size={48} /><p>Нет данных за период</p></div>
            )
          ) : <LineSkeleton height={250} />}
        </div>

        {/* Live chat (real-time via WebSocket) */}
        {streamer && (
          <LiveChat
            streamerId={streamer.id}
            login={streamer.login}
            isLive={streamer.is_live}
            height={370}
          />
        )}

        {/* Silent lurkers (IRC NAMES presence) */}
        <div className="glass" style={{ padding: 20 }}>
          <div className="flex items-center justify-between mb-4">
            <h2 className="m-0" style={{ fontSize: 18, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
              <Eye size={18} /> Зрители в чате
            </h2>
            {presenceLive && (
              <span className="text-xs text-muted">
                обновлено {new Date(presenceLive.ts).toLocaleTimeString('ru-RU')}
              </span>
            )}
          </div>
          {!presence ? (
            <div className="skeleton" style={{ height: 120 }} />
          ) : (
            <>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 10 }}>
                <span style={{ fontSize: 40, fontWeight: 800, color: 'var(--purple)', lineHeight: 1 }}>
                  {presenceLive?.size ?? presence.snapshot_size ?? presence.present_total}
                </span>
                <span className="text-sm text-dim">в юзерлисте чата</span>
              </div>
              <div className="grid grid-stats mt-4" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))' }}>
                <div className="stat-mini">
                  <UserX size={15} style={{ color: 'var(--orange)' }} />
                  <span style={{ fontWeight: 700 }}>{presence.silent}</span>
                  <span className="text-xs text-dim">молчат ({presence.silent_pct}%)</span>
                </div>
                <div className="stat-mini">
                  <PenLine size={15} style={{ color: 'var(--green)' }} />
                  <span style={{ fontWeight: 700 }}>{presence.chatters}</span>
                  <span className="text-xs text-dim">писали</span>
                </div>
                <div className="stat-mini" title="Вход/выход из чата за 10 минут (JOIN/PART)">
                  <span style={{ fontWeight: 700, color: 'var(--green)' }}>+{presence.joins_10m}</span>
                  <span style={{ fontWeight: 700, color: 'var(--danger)' }}>−{presence.parts_10m}</span>
                  <span className="text-xs text-dim">за 10 мин</span>
                </div>
              </div>
              <p className="text-xs text-muted mt-4 mb-0">
                Молчаливые зрители видны по юзерлисту IRC — они не пишут, но сидят в чате.
                Аномально много «молчаливых», пришедших одновременно — признак накрутки.
              </p>
            </>
          )}
        </div>

        {/* Viewer anomalies (nameless forensics) */}
        <div className="glass" style={{ padding: 20 }}>
          <h2 className="m-0 mb-4" style={{ fontSize: 18, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
            <TriangleAlert size={18} style={{ color: anomalies?.flags_count ? '#ff6600' : 'var(--green)' }} />
            Аномалии зрителей за 24ч
          </h2>
          {!anomalies ? (
            <div className="skeleton" style={{ height: 100 }} />
          ) : !anomalies.flags_count ? (
            <p className="text-sm text-dim">Подозрительных паттернов не найдено — динамика зрителей выглядит естественно.</p>
          ) : (
            <>
              {anomalies.flags.slice(0, 4).map((f, i) => (
                <div key={i} className="lc-event" style={{
                  borderLeft: `3px solid ${f.severity === 'high' ? 'var(--danger)' : 'var(--orange)'}`,
                  paddingLeft: 10, marginBottom: 8,
                }}>
                  <b>{f.type === 'plateau' ? 'Плато' : f.type === 'step' ? 'Скачок' : 'Мёртвый чат'}</b>{' '}
                  <span className="text-xs text-muted">
                    {new Date(f.start + 'Z').toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}–
                    {new Date(f.end + 'Z').toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}
                  </span>
                  <div className="text-sm text-dim">{f.detail}</div>
                </div>
              ))}
              {anomalies.flags_count > 4 && (
                <p className="text-xs text-muted mb-0">…и ещё {anomalies.flags_count - 4} флагов</p>
              )}
            </>
          )}
        </div>
      </div>

      {/* Stats summary */}
      <div className="grid grid-stats mb-4">
        {stats ? (
          <>
            <div className="glass stat-card">
              <div className="stat-value">{formatCount(Math.round(stats.avg_peak))}</div>
              <div className="stat-label">Средний пик</div>
            </div>
            <div className="glass stat-card">
              <div className="stat-value" style={{ color: 'var(--green)' }}>{formatCount(stats.max_peak)}</div>
              <div className="stat-label">Максимум</div>
            </div>
            <div className="glass stat-card">
              <div className="stat-value" style={{ color: 'var(--orange)' }}>{formatCount(Math.round(stats.median_peak))}</div>
              <div className="stat-label">Медиана</div>
            </div>
            <div className="glass stat-card">
              <div className="stat-value">{stats.sessions}</div>
              <div className="stat-label">Сессий</div>
            </div>
            <div className="glass stat-card">
              <div className="stat-value">{formatDuration(stats.total_duration)}</div>
              <div className="stat-label">Всего стримил</div>
            </div>
          </>
        ) : (
          Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="glass stat-card">
              <div className="skeleton" style={{ height: 32, width: 60, margin: '0 auto' }} />
            </div>
          ))
        )}
      </div>

      <div className="grid grid-2 mb-4">
        {/* Category pie chart */}
        <div className="glass" style={{ padding: 20 }}>
          <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
            <PieIcon size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
            Любимые категории
          </h2>
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-dim">Период</span>
            <div className="flex gap-2">
              {['24h', '7d', '30d'].map((p) => (
                <button key={p} className={`btn btn-sm ${statsPeriod === p ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setStatsPeriod(p)}>
                  {p === '24h' ? '24ч' : p === '7d' ? '7д' : '30д'}
                </button>
              ))}
            </div>
          </div>
          {stats?.categories?.length > 0 ? (
            <PieChartCard data={stats.categories} dataKey="count" nameKey="game" height={250} />
          ) : (
            <div className="empty-state"><PieIcon size={48} /><p>Нет данных</p></div>
          )}
        </div>

        {/* Peak by day bar chart */}
        <div className="glass" style={{ padding: 20 }}>
          <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
            <BarChart3 size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
            Пик онлайна по дням
          </h2>
          {stats?.peaks_by_day?.length > 0 ? (
            <BarChartCard
              data={stats.peaks_by_day.map((d) => ({ name: d.date.slice(5), count: d.peak }))}
              dataKey="count"
              nameKey="name"
              height={250}
            />
          ) : (
            <div className="empty-state"><BarChart3 size={48} /><p>Нет данных</p></div>
          )}
        </div>
      </div>

      {/* Heatmap */}
      <div className="glass mb-4" style={{ padding: 20 }}>
        <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
          <Calendar size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
          Активность по дням и часам
        </h2>
        {heatmap ? <Heatmap cells={heatmap} /> : <LineSkeleton height={200} />}
      </div>

      {/* Chat activity: who writes & what they write */}
      {chatStats && (
        <div className="glass mb-4" style={{ padding: 20 }}>
          <div className="flex items-center justify-between mb-4" style={{ flexWrap: 'wrap', gap: 8 }}>
            <h2 style={{ fontSize: 18, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
              <MessageSquare size={20} /> Активность чата
            </h2>
            <div className="flex gap-2">
              {[1, 3, 12, 24].map((h) => (
                <button key={h} className={`btn btn-sm ${chatWindow === h ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setChatWindow(h)}>
                  {h}ч
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-stats mb-4">
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value">{formatCount(chatStats.total_messages)}</div>
              <div className="stat-label">Сообщений за {chatStats.window_hours}ч</div>
            </div>
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value" style={{ color: 'var(--green)' }}>{formatCount(chatStats.unique_chatters)}</div>
              <div className="stat-label">Уникальных участников</div>
            </div>
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value" style={{ color: 'var(--orange)' }}>{chatStats.messages_per_minute}</div>
              <div className="stat-label">Сообщений в минуту</div>
            </div>
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value" style={{ color: chatStats.avg_bot_score >= 30 ? '#ff6600' : 'var(--text)' }}>
                {chatStats.avg_bot_score}
              </div>
              <div className="stat-label">Средний бот-скор</div>
            </div>
          </div>

          <ChatTimelineChart data={chatStats.timeline} height={180} />

          <div className="grid grid-2" style={{ marginTop: 16 }}>
            {/* Who writes */}
            <div>
              <h3 style={{ fontSize: 14, fontWeight: 700, marginBottom: 8, color: 'var(--text-dim)' }}>
                Кто пишет (топ участников)
              </h3>
              <div style={{ maxHeight: 320, overflowY: 'auto' }}>
                {(chatStats.top_chatters || []).map((u) => (
                  <Link key={u.user_id} to={`/user/${u.user_id}`} className="flex items-center justify-between"
                    style={{ padding: '7px 4px', borderBottom: '1px solid var(--border)', textDecoration: 'none', color: 'inherit' }}>
                    <div style={{ minWidth: 0 }}>
                      <span style={{ fontWeight: 600, fontSize: 13, color: u.user_color || 'var(--text)' }}>
                        {u.display_name}
                      </span>
                      <span className="text-xs text-muted" style={{ marginLeft: 6 }}>@{u.login}</span>
                    </div>
                    <div className="flex items-center gap-2" style={{ flexShrink: 0 }}>
                      <BotScoreBadge score={u.bot_score} />
                      <span style={{ fontWeight: 700, fontSize: 13 }}>{u.message_count}</span>
                    </div>
                  </Link>
                ))}
                {!chatStats.top_chatters?.length && (
                  <p className="text-sm text-muted">Пока нет сообщений</p>
                )}
              </div>
            </div>

            {/* What they write */}
            <div>
              <h3 style={{ fontSize: 14, fontWeight: 700, marginBottom: 8, color: 'var(--text-dim)' }}>
                <PenLine size={14} style={{ display: 'inline', marginRight: 4 }} />
                О чём пишут (топ слов)
              </h3>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {(chatStats.top_words || []).map(({ word, count }) => (
                  <span key={word} className="tag" style={{ fontSize: 13, padding: '4px 12px' }}>
                    {word} <b style={{ color: 'var(--purple)', marginLeft: 4 }}>{count}</b>
                  </span>
                ))}
                {!chatStats.top_words?.length && (
                  <p className="text-sm text-muted">Недостаточно данных для анализа</p>
                )}
              </div>
            </div>
          </div>
        </div>
      )}


      {/* Bot Analysis Dashboard */}
      {botData && (
        <div className="glass mb-4" style={{ padding: 20 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16 }}>
            <h2 style={{ fontSize: 18, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
              <Bot size={20} style={{ color: '#ff0033' }} /> Анализ ботов в чате
            </h2>
            <Link to={`/bot-report/${streamer.id}`} className="btn btn-ghost btn-sm" style={{ marginLeft: 'auto' }}>
              <FileText size={14} /> Полный отчёт
            </Link>
          </div>
          <div className="grid grid-stats mb-4" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))' }}>
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value">{botData.total_users}</div>
              <div className="stat-label">Всего пользователей</div>
            </div>
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value" style={{ color: '#ff0033' }}>{botData.bot_count}</div>
              <div className="stat-label">Ботов</div>
            </div>
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value" style={{ color: '#ffaa00' }}>{botData.suspicious_count}</div>
              <div className="stat-label">Подозрительных</div>
            </div>
            <div className="glass stat-card" style={{ padding: 16 }}>
              <div className="stat-value" style={{ color: botData.bot_percentage > 20 ? '#ff6600' : 'var(--green)' }}>
                {botData.bot_percentage}%
              </div>
              <div className="stat-label">Доля ботов</div>
            </div>
          </div>

          {/* Top bots in this channel */}
          {botData.top_bots?.length > 0 && (
            <div style={{ marginBottom: 16 }}>
              <h3 style={{ fontSize: 14, fontWeight: 700, marginBottom: 8, color: 'var(--text-dim)' }}>Топ ботов</h3>
              <div className="grid grid-cards">
                {botData.top_bots.slice(0, 6).map((bot) => (
                  <Link key={bot.user_id} to={`/user/${bot.user_id}`} className="glass" style={{
                    padding: 12,
                    textDecoration: 'none',
                    color: 'inherit',
                    borderLeft: `4px solid ${getBotColor(bot.bot_score)}`,
                  }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontWeight: 700, fontSize: 14 }}>{bot.display_name}</span>
                      <BotScoreBadge score={bot.bot_score} />
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                      {bot.message_count} сообщений
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          )}

          {/* All users in this streamer's chat */}
          {streamerUsers && streamerUsers.length > 0 && (
            <div>
              <h3 style={{ fontSize: 14, fontWeight: 700, marginBottom: 8, color: 'var(--text-dim)' }}>
                Пользователи чата ({streamerUsers.length})
              </h3>
              <div style={{ overflowX: 'auto' }}>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Пользователь</th>
                      <th>Оценка</th>
                      <th>Сообщений</th>
                      <th>Подписчик</th>
                      <th>Модератор</th>
                      <th>Бейджи</th>
                      <th>Цвет</th>
                    </tr>
                  </thead>
                  <tbody>
                    {streamerUsers.slice(0, 30).map((u) => (
                      <tr key={u.user_id}>
                        <td>
                          <Link to={`/user/${u.user_id}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>
                            {u.display_name}
                          </Link>
                          <div className="text-sm text-dim">@{u.login}</div>
                        </td>
                        <td><BotScoreBadge score={u.bot_score} /></td>
                        <td style={{ fontWeight: 700 }}>{u.message_count}</td>
                        <td>{u.is_subscriber ? '✅' : '—'}</td>
                        <td>{u.is_moderator ? '✅' : '—'}</td>
                        <td>{u.badge_count || 0}</td>
                        <td>
                          {u.has_color ? (
                            <div style={{ width: 16, height: 16, borderRadius: 3, background: u.user_color, display: 'inline-block' }} />
                          ) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Session history */}
      <div className="glass" style={{ padding: 20 }}>
        <div className="flex items-center justify-between mb-4">
          <h2 style={{ fontSize: 18, fontWeight: 700 }}>
            <Calendar size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
            История стримов
          </h2>
          <button className="btn btn-ghost btn-sm" onClick={() => api.exportSessions(streamer.id, 'csv')}>
            <Download size={14} /> Экспорт CSV
          </button>
        </div>
        {sessions ? (
          sessions.length > 0 ? (
            <div style={{ overflowX: 'auto' }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Дата</th>
                    <th>Игра</th>
                    <th>Пик</th>
                    <th>Средний</th>
                    <th>Длительность</th>
                    <th>Теги</th>
                  </tr>
                </thead>
                <tbody>
                  {sessions.map((s) => (
                    <tr key={s.id}>
                      <td className="text-sm">{formatDateTime(s.started_at)}</td>
                      <td>{s.game_name || '—'}</td>
                      <td style={{ fontWeight: 700, color: 'var(--purple)' }}>{formatCount(s.peak_viewers)}</td>
                      <td className="text-sm text-dim">{formatCount(Math.round(s.avg_viewers))}</td>
                      <td className="text-sm text-dim">{formatDuration(s.duration_seconds)}</td>
                      <td>
                        {s.tags?.map((t) => <span key={t} className="tag">{t}</span>)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state"><Calendar size={48} /><p>Нет записанных сессий</p></div>
          )
        ) : <TableSkeleton rows={5} />}
      </div>
    </div>
  )
}
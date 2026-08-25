import { useState, useEffect, useCallback } from 'react'
import { Link } from 'react-router-dom'
import {
  Bot, Users, ShieldAlert, Activity, Search, Filter, TrendingUp,
  AlertTriangle, Download, FileText, Eye, MessageSquare, Hash,
  Radio, Zap, Target, ChevronRight, RefreshCw,
} from 'lucide-react'
import { api } from '../api/client'
import { formatCount, formatDateTime } from '../hooks/useUtils'
import BotScoreBadge, { getBotColor, getBotLabel } from '../components/BotScoreBadge'
import { TableSkeleton, LineSkeleton } from '../components/Skeleton'
import { useAutoRefresh } from '../hooks/useAutoRefresh'

export default function BotAnalysis() {
  const [dashboard, setDashboard] = useState(null)
  const [users, setUsers] = useState(null)
  const [botOnly, setBotOnly] = useState(false)
  const [search, setSearch] = useState('')
  const [view, setView] = useState('overview') // overview | streamers | users
  const [loading, setLoading] = useState(true)

  const loadData = useCallback(async () => {
    try {
      const [dash, u] = await Promise.all([
        api.getBotDashboard(),
        api.listUsers(botOnly, 200),
      ])
      setDashboard(dash)
      setUsers(u)
    } catch (err) {
      console.error('BotAnalysis load error:', err)
    } finally {
      setLoading(false)
    }
  }, [botOnly])

  useEffect(() => { loadData() }, [loadData])
  useAutoRefresh(loadData, 15000)

  const filteredUsers = users?.filter((u) =>
    !search || u.login.toLowerCase().includes(search.toLowerCase()) || u.display_name.toLowerCase().includes(search.toLowerCase())
  ) || []

  const dist = dashboard?.distribution || {}
  const distLabels = {
    human: { label: 'Люди', color: '#00cc44', icon: Users },
    possible: { label: 'Возможные боты', color: '#ffdd00', icon: AlertTriangle },
    suspicious: { label: 'Подозрительные', color: '#ffaa00', icon: ShieldAlert },
    likely_bot: { label: 'Вероятные боты', color: '#ff6600', icon: Bot },
    definite_bot: { label: 'Точно боты', color: '#ff0033', icon: Bot },
  }

  const gs = dashboard?.global_stats || {}

  return (
    <div className="main-content">
      {/* Header with title and actions */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12, marginBottom: 20 }}>
        <h1 className="page-title" style={{ margin: 0 }}>
          <Bot size={28} /> Анализ ботов
        </h1>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="btn btn-ghost btn-sm" onClick={() => { setLoading(true); loadData() }}>
            <RefreshCw size={14} /> Обновить
          </button>
          <button className="btn btn-ghost btn-sm" onClick={() => api.exportObsidian()}>
            <FileText size={14} /> Obsidian экспорт
          </button>
        </div>
      </div>

      {/* Tab switcher */}
      <div className="glass" style={{ padding: 4, display: 'inline-flex', gap: 4, marginBottom: 20, borderRadius: 12 }}>
        {[
          { key: 'overview', label: 'Обзор', icon: Activity },
          { key: 'streamers', label: 'По стримерам', icon: Users },
          { key: 'users', label: 'Все пользователи', icon: Bot },
        ].map((tab) => (
          <button
            key={tab.key}
            className={`btn btn-sm ${view === tab.key ? 'btn-primary' : 'btn-ghost'}`}
            onClick={() => setView(tab.key)}
            style={{ borderRadius: 8 }}
          >
            <tab.icon size={14} style={{ marginRight: 4 }} />
            {tab.label}
          </button>
        ))}
      </div>

      {loading ? (
        <LineSkeleton height={400} />
      ) : view === 'overview' ? (
        <>
          {/* Global stats cards */}
          <div className="grid grid-stats mb-4">
            <StatCard icon={Users} color="var(--purple)" value={formatCount(gs.total_streamers)} label="Стримеров" />
            <StatCard icon={Activity} color="var(--orange)" value={formatCount(gs.total_users)} label="Пользователей" />
            <StatCard icon={Bot} color="#ff0033" value={formatCount(gs.total_bots)} label="Ботов обнаружено" />
            <StatCard icon={MessageSquare} color="var(--green)" value={formatCount(gs.total_messages)} label="Сообщений" />
            <StatCard icon={Target} color={gs.bot_percentage > 20 ? '#ff6600' : 'var(--green)'} value={`${gs.bot_percentage}%`} label="Доля ботов" />
          </div>

          {/* Per-streamer bot counts - THE MOST IMPORTANT SECTION */}
          <div className="glass mb-4" style={{ padding: 20 }}>
            <h2 style={{ fontSize: 18, fontWeight: 700, marginBottom: 16, display: 'flex', alignItems: 'center', gap: 8 }}>
              <ShieldAlert size={20} style={{ color: '#ff0033' }} /> Боты по стримерам
            </h2>
            {dashboard?.streamers?.length > 0 ? (
              <div className="grid grid-cards">
                {dashboard.streamers.map((s) => (
                  <Link
                    key={s.streamer_id}
                    to={`/bot-report/${s.streamer_id}`}
                    className="glass streamer-bot-card"
                    style={{
                      padding: 16,
                      textDecoration: 'none',
                      color: 'inherit',
                      borderLeft: `4px solid ${s.bot_count > 0 ? '#ff0033' : 'var(--green)'}`,
                      transition: 'transform 0.15s ease, box-shadow 0.15s ease',
                    }}
                  >
                    {/* Streamer header */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
                      {s.profile_image_url ? (
                        <img src={s.profile_image_url} alt={s.display_name} style={{ width: 40, height: 40, borderRadius: '50%', objectFit: 'cover' }} />
                      ) : (
                        <div style={{ width: 40, height: 40, borderRadius: '50%', background: 'var(--bg-elevated)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                          <Users size={20} />
                        </div>
                      )}
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div style={{ fontWeight: 700, fontSize: 15, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {s.display_name}
                        </div>
                        <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                          {s.is_live && <span style={{ color: 'var(--red)', fontWeight: 700 }}>● LIVE </span>}
                          {formatCount(s.current_viewers)} зрителей
                        </div>
                      </div>
                      <ChevronRight size={16} style={{ color: 'var(--text-dim)' }} />
                    </div>

                    {/* Bot stats grid */}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
                      <div style={{ textAlign: 'center', padding: 8, borderRadius: 8, background: 'var(--bg-elevated)' }}>
                        <div style={{ fontSize: 20, fontWeight: 800, color: s.bot_count > 0 ? '#ff0033' : 'var(--text)' }}>
                          {s.bot_count}
                        </div>
                        <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>ботов</div>
                      </div>
                      <div style={{ textAlign: 'center', padding: 8, borderRadius: 8, background: 'var(--bg-elevated)' }}>
                        <div style={{ fontSize: 20, fontWeight: 800, color: s.suspicious_count > 0 ? '#ffaa00' : 'var(--text)' }}>
                          {s.suspicious_count}
                        </div>
                        <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>подозр.</div>
                      </div>
                      <div style={{ textAlign: 'center', padding: 8, borderRadius: 8, background: 'var(--bg-elevated)' }}>
                        <div style={{ fontSize: 20, fontWeight: 800 }}>
                          {s.total_users}
                        </div>
                        <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>всего</div>
                      </div>
                    </div>

                    {/* Bot percentage bar */}
                    <div style={{ marginTop: 10 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--text-dim)', marginBottom: 4 }}>
                        <span>Доля ботов</span>
                        <span style={{ fontWeight: 700, color: s.bot_percentage > 20 ? '#ff6600' : 'var(--green)' }}>
                          {s.bot_percentage}%
                        </span>
                      </div>
                      <div style={{ height: 6, borderRadius: 3, background: 'var(--bg-elevated)', overflow: 'hidden' }}>
                        <div
                          style={{
                            width: `${Math.min(s.bot_percentage, 100)}%`,
                            height: '100%',
                            borderRadius: 3,
                            background: s.bot_percentage > 30 ? '#ff0033' : s.bot_percentage > 15 ? '#ff6600' : s.bot_percentage > 5 ? '#ffaa00' : 'var(--green)',
                            transition: 'width 0.3s ease',
                          }}
                        />
                      </div>
                    </div>

                    {/* Messages count */}
                    <div style={{ marginTop: 8, fontSize: 12, color: 'var(--text-dim)', display: 'flex', gap: 12 }}>
                      <span><MessageSquare size={12} style={{ display: 'inline', marginRight: 2 }} /> {formatCount(s.total_messages)}</span>
                      <span>Ср. скор: {s.avg_bot_score}</span>
                    </div>
                  </Link>
                ))}
              </div>
            ) : (
              <div className="empty-state">
                <Users size={48} />
                <p>Нет отслеживаемых стримеров</p>
              </div>
            )}
          </div>

          {/* Distribution + Top bots */}
          <div className="grid grid-2 mb-4">
            {/* Distribution */}
            <div className="glass" style={{ padding: 20 }}>
              <h2 style={{ fontSize: 18, fontWeight: 700, marginBottom: 16 }}>Распределение</h2>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {Object.entries(distLabels).map(([key, info]) => {
                  const count = dist[key] || 0
                  const total = Object.values(dist).reduce((a, b) => a + b, 0) || 1
                  const pct = (count / total * 100).toFixed(1)
                  return (
                    <div key={key}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                        <div style={{ width: 12, height: 12, borderRadius: 3, background: info.color }} />
                        <span style={{ fontWeight: 600, fontSize: 14 }}>{info.label}</span>
                        <span style={{ flex: 1 }} />
                        <span style={{ fontWeight: 800, fontSize: 16, color: info.color }}>{count}</span>
                        <span style={{ fontSize: 12, color: 'var(--text-dim)' }}>{pct}%</span>
                      </div>
                      <div style={{ height: 8, borderRadius: 4, background: 'var(--bg-elevated)', overflow: 'hidden' }}>
                        <div style={{ width: `${pct}%`, height: '100%', background: info.color, borderRadius: 4, transition: 'width 0.3s ease' }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Top bots */}
            <div className="glass" style={{ padding: 20 }}>
              <h2 style={{ fontSize: 18, fontWeight: 700, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
                <ShieldAlert size={20} style={{ color: '#ff0033' }} /> Топ ботов
              </h2>
              {dashboard?.top_bots?.length > 0 ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {dashboard.top_bots.slice(0, 8).map((bot, i) => (
                    <Link
                      key={bot.twitch_user_id}
                      to={`/user/${bot.twitch_user_id}`}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 10,
                        padding: 10,
                        borderRadius: 10,
                        background: 'var(--bg-elevated)',
                        textDecoration: 'none',
                        color: 'inherit',
                        borderLeft: `3px solid ${getBotColor(bot.bot_score)}`,
                        transition: 'transform 0.1s ease',
                      }}
                    >
                      <span style={{ fontSize: 16, fontWeight: 800, color: 'var(--text-dim)', minWidth: 24 }}>#{i + 1}</span>
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div style={{ fontWeight: 700, fontSize: 14 }}>{bot.display_name}</div>
                        <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>
                          {formatCount(bot.total_messages)} сообщ. · {bot.total_channels} каналов
                        </div>
                      </div>
                      <BotScoreBadge score={bot.bot_score} size="md" />
                    </Link>
                  ))}
                </div>
              ) : (
                <div className="empty-state">
                  <Bot size={48} />
                  <p>Боты ещё не обнаружены</p>
                </div>
              )}
            </div>
          </div>
        </>
      ) : view === 'streamers' ? (
        /* Streamers view - detailed table */
        <div className="glass" style={{ padding: 20 }}>
          <h2 style={{ fontSize: 18, fontWeight: 700, marginBottom: 16 }}>Боты по стримерам</h2>
          {dashboard?.streamers?.length > 0 ? (
            <table className="table">
              <thead>
                <tr>
                  <th>Стример</th>
                  <th>Статус</th>
                  <th>Зрителей</th>
                  <th>Пользователей</th>
                  <th>Ботов</th>
                  <th>Подозрительных</th>
                  <th>Доля ботов</th>
                  <th>Ср. скор</th>
                  <th>Сообщений</th>
                  <th>Отчёт</th>
                </tr>
              </thead>
              <tbody>
                {dashboard.streamers.map((s) => (
                  <tr key={s.streamer_id}>
                    <td>
                      <Link to={`/streamer/${s.login}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>
                        {s.display_name}
                      </Link>
                    </td>
                    <td>{s.is_live ? <span style={{ color: 'var(--red)', fontWeight: 700 }}>LIVE</span> : '—'}</td>
                    <td>{formatCount(s.current_viewers)}</td>
                    <td style={{ fontWeight: 700 }}>{s.total_users}</td>
                    <td style={{ fontWeight: 700, color: s.bot_count > 0 ? '#ff0033' : 'var(--text)' }}>{s.bot_count}</td>
                    <td style={{ color: s.suspicious_count > 0 ? '#ffaa00' : 'var(--text)' }}>{s.suspicious_count}</td>
                    <td>
                      <span style={{ fontWeight: 700, color: s.bot_percentage > 20 ? '#ff6600' : 'var(--green)' }}>
                        {s.bot_percentage}%
                      </span>
                    </td>
                    <td>{s.avg_bot_score}</td>
                    <td>{formatCount(s.total_messages)}</td>
                    <td>
                      <Link to={`/bot-report/${s.streamer_id}`} className="btn btn-ghost btn-sm" style={{ padding: '2px 8px' }}>
                        <FileText size={12} />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="empty-state"><Users size={48} /><p>Нет стримеров</p></div>
          )}
        </div>
      ) : (
        /* Users view - all users table */
        <div className="glass" style={{ padding: 20 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12, marginBottom: 16 }}>
            <h2 style={{ fontSize: 18, fontWeight: 700 }}>Все пользователи</h2>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <div style={{ position: 'relative' }}>
                <Search size={16} style={{ position: 'absolute', left: 10, top: 10, color: 'var(--text-dim)' }} />
                <input
                  type="text"
                  placeholder="Поиск..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  style={{ paddingLeft: 32, paddingRight: 12, padding: '8px 12px 8px 32px', borderRadius: 8, border: '1px solid var(--glass-border)', background: 'var(--bg-elevated)', color: 'var(--text)', fontSize: 14, width: 200 }}
                />
              </div>
              <button
                className={`btn btn-sm ${botOnly ? 'btn-primary' : 'btn-ghost'}`}
                onClick={() => setBotOnly(!botOnly)}
              >
                <Filter size={14} style={{ marginRight: 4 }} />
                {botOnly ? 'Только боты' : 'Все'}
              </button>
            </div>
          </div>

          {users ? (
            filteredUsers.length > 0 ? (
              <table className="table">
                <thead>
                  <tr>
                    <th>Пользователь</th>
                    <th>Оценка</th>
                    <th>Сообщений</th>
                    <th>Каналов</th>
                    <th>Первое</th>
                    <th>Последнее</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredUsers.map((u) => (
                    <tr key={u.twitch_user_id}>
                      <td>
                        <Link to={`/user/${u.twitch_user_id}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>
                          {u.display_name}
                        </Link>
                        <div className="text-sm text-dim">@{u.login}</div>
                      </td>
                      <td><BotScoreBadge score={u.bot_score} /></td>
                      <td style={{ fontWeight: 700 }}>{formatCount(u.total_messages)}</td>
                      <td>{u.total_channels}</td>
                      <td className="text-sm text-dim">{u.first_seen ? formatDateTime(u.first_seen) : '—'}</td>
                      <td className="text-sm text-dim">{u.last_seen ? formatDateTime(u.last_seen) : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="empty-state">
                <Users size={48} />
                <p>{botOnly ? 'Боты не обнаружены' : 'Нет пользователей'}</p>
              </div>
            )
          ) : (
            <TableSkeleton rows={10} />
          )}
        </div>
      )}
    </div>
  )
}

function StatCard({ icon: Icon, color, value, label }) {
  return (
    <div className="glass stat-card" style={{ position: 'relative', overflow: 'hidden' }}>
      <Icon size={20} style={{ color, marginBottom: 8 }} />
      <div className="stat-value" style={{ color }}>{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  )
}
import { useState, useEffect, useCallback } from 'react'
import { Link } from 'react-router-dom'
import { Network, Users, Zap, ChevronDown, ChevronRight, RefreshCw, Eye, Ghost } from 'lucide-react'
import { api } from '../api/client'
import { useAutoRefresh } from '../hooks/useAutoRefresh'
import BotScoreBadge from '../components/BotScoreBadge'

const PERIODS = [
  { days: 1, label: '24 часа' },
  { days: 7, label: '7 дней' },
  { days: 30, label: '30 дней' },
]

function jaccardColor(j) {
  if (!j || j <= 0.001) return 'transparent'
  const alpha = Math.min(0.75, 0.12 + j * 2.2)
  return `rgba(145, 70, 255, ${alpha.toFixed(3)})`
}

export default function Audience() {
  const [days, setDays] = useState(7)
  const [overlap, setOverlap] = useState(null)
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [expandedPair, setExpandedPair] = useState(null)
  const [travelers, setTravelers] = useState(null)
  const [presence, setPresence] = useState(null)
  const [silent, setSilent] = useState(null)
  const [silentStats, setSilentStats] = useState(null)
  const [error, setError] = useState(null)

  // --- matrix ---
  useEffect(() => {
    setOverlap(null)
    api.getAudienceOverlap(days).then((d) => {
      setOverlap(d)
      setSelectedId((prev) => (prev && d.streamers.some((s) => s.id === prev) ? prev : d.streamers[0]?.id ?? null))
    }).catch((e) => setError(e.message))
  }, [days])

  // --- drill-down for selected streamer ---
  useEffect(() => {
    if (!selectedId) return
    setDetail(null)
    setExpandedPair(null)
    api.getAudienceDetail(selectedId, days).then(setDetail).catch(() => {})
  }, [selectedId, days])

  // --- travelers ---
  useEffect(() => {
    setTravelers(null)
    api.getTravelers(days, 3).then(setTravelers).catch(() => {})
  }, [days])

  // --- silent lurkers (IRC NAMES presence) ---
  const loadSilent = useCallback(() => {
    api.getSilentTravelers(days, 3).then(setSilent).catch(() => {})
    api.getPresenceStats().then(setSilentStats).catch(() => {})
  }, [days])
  useEffect(() => { loadSilent() }, [loadSilent])
  useAutoRefresh(loadSilent, 60000)

  // --- live co-presence ---
  const loadPresence = useCallback(() => {
    api.getCoPresence(10).then(setPresence).catch(() => {})
  }, [])
  useEffect(() => { loadPresence() }, [loadPresence])
  useAutoRefresh(loadPresence, 15000)

  if (error) {
    return (
      <div className="main-content">
        <h1 className="page-title"><Network size={28} /> Смежность аудиторий</h1>
        <div className="empty-state"><p style={{ color: 'var(--red)' }}>{error}</p></div>
      </div>
    )
  }

  // Matrix helpers
  const streamers = overlap?.streamers || []
  const pairMap = new Map()
  overlap?.pairs.forEach((p) => {
    pairMap.set(`${p.a_id}-${p.b_id}`, p)
    pairMap.set(`${p.b_id}-${p.a_id}`, p)
  })

  return (
    <div className="main-content">
      <h1 className="page-title">
        <Network size={28} /> Смежность аудиторий
      </h1>
      <p className="text-sm text-dim mb-4" style={{ maxWidth: 820 }}>
        Кто из пользователей появляется в чатах нескольких стримеров одновременно или мигрирует
        между каналами — главный признак накрутки: бот-фермы обслуживают сразу несколько клиентов.
        Высокое пересечение аудиторий у несвязанных каналов — прямая улика.
      </p>

      {/* Period */}
      <div className="flex gap-2 mb-4">
        {PERIODS.map((p) => (
          <button key={p.days} className={`btn btn-sm ${days === p.days ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setDays(p.days)}>
            {p.label}
          </button>
        ))}
      </div>

      <div className="grid grid-2 mb-4">
        {/* Overlap matrix */}
        <div className="glass" style={{ padding: 20, overflowX: 'auto' }}>
          <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
            <Network size={18} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
            Пересечение аудиторий ({overlap ? `${overlap.pairs.length} пар` : '…'})
          </h2>
          {!overlap ? (
            <div className="skeleton" style={{ height: 240 }} />
          ) : streamers.length < 2 ? (
            <div className="empty-state"><Users size={40} /><p>Нужно минимум два отслеживаемых стримера с историей чата</p></div>
          ) : (
            <table className="table matrix-table">
              <thead>
                <tr>
                  <th />
                  {streamers.map((s) => (
                    <th key={s.id} title={s.display_name} className="matrix-head">{s.display_name.slice(0, 10)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {streamers.map((row) => (
                  <tr key={row.id}>
                    <td className="matrix-name">
                      <Link to={`/streamer/${row.login}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>
                        {row.display_name}
                      </Link>
                      <div className="text-xs text-muted">{row.unique_users} юзеров</div>
                    </td>
                    {streamers.map((col) => {
                      if (col.id === row.id) {
                        return <td key={col.id} className="matrix-cell diag">{row.unique_users}</td>
                      }
                      const p = pairMap.get(`${row.id}-${col.id}`)
                      const shared = p?.shared_users || 0
                      return (
                        <td
                          key={col.id}
                          className="matrix-cell"
                          style={{ background: jaccardColor(p?.jaccard), cursor: shared > 0 ? 'pointer' : 'default', fontWeight: shared >= 5 ? 700 : 400 }}
                          title={`${row.display_name} ∩ ${col.display_name}: ${shared} общих (Жаккар ${((p?.jaccard || 0) * 100).toFixed(1)}%)`}
                          onClick={() => shared > 0 && setSelectedId(row.id)}
                        >
                          {shared || ''}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {/* Live co-presence */}
        <div className="glass live-feed-panel" style={{ padding: 20 }}>
          <div className="flex items-center gap-3 mb-2">
            <span className="live-dot on" />
            <h2 className="m-0" style={{ fontSize: 18, fontWeight: 700 }}>
              <Zap size={18} style={{ display: 'inline', marginRight: 6, verticalAlign: 'middle' }} />
              Одновременное присутствие
            </h2>
            <button className="btn btn-icon btn-ghost btn-sm" style={{ marginLeft: 'auto' }} onClick={loadPresence} title="Обновить">
              <RefreshCw size={14} />
            </button>
          </div>
          <p className="text-xs text-muted mb-4">Юзеры, пишущие в 2+ чатах за последние 10 минут</p>
          {!presence ? (
            <div className="skeleton" style={{ height: 200 }} />
          ) : presence.users.length === 0 ? (
            <div className="empty-state" style={{ padding: 30 }}><Zap size={36} /><p>Пока никто не сидит в двух чатах сразу</p></div>
          ) : (
            <div style={{ maxHeight: 320, overflowY: 'auto' }}>
              {presence.users.map((u) => (
                <Link key={u.user_id} to={`/user/${u.user_id}`} className="feed-item" style={{ textDecoration: 'none', color: 'inherit' }}>
                  <span className="feed-accent" style={{ background: u.is_bot ? 'var(--danger)' : u.simultaneous ? 'var(--orange)' : 'var(--purple)' }} />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <span className="font-bold" style={{ fontSize: 13 }}>{u.display_name}</span>
                      {u.simultaneous && <span className="tag" style={{ color: 'var(--orange)', borderColor: 'var(--orange)' }}>одновременно</span>}
                      <BotScoreBadge score={u.bot_score} />
                    </div>
                    <div className="text-xs text-dim" style={{ marginTop: 2 }}>
                      в чатах: {u.channels.map((c) => c.display_name).join(' · ')}
                    </div>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Drill-down: selected streamer vs others */}
      <div className="glass mb-4" style={{ padding: 20 }}>
        <div className="flex items-center gap-3 mb-4" style={{ flexWrap: 'wrap' }}>
          <h2 className="m-0" style={{ fontSize: 18, fontWeight: 700 }}>
            <Users size={18} style={{ display: 'inline', marginRight: 6, verticalAlign: 'middle' }} />
            Общие пользователи по парам
          </h2>
          <select className="search-input" style={{ width: 'auto', minWidth: 200, marginLeft: 'auto', paddingLeft: 12 }}
            value={selectedId ?? ''} onChange={(e) => setSelectedId(Number(e.target.value))}>
            {streamers.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
          </select>
        </div>
        {!detail ? (
          <TableSkeletonInline />
        ) : detail.others.length === 0 ? (
          <div className="empty-state" style={{ padding: 30 }}><Users size={40} /><p>Нет пересечений за период</p></div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {detail.others.map((o) => {
              const open = expandedPair === o.other_id
              const botShare = o.users.length ? Math.round((o.bots_among / o.users.length) * 100) : 0
              return (
                <div key={o.other_id} className="glass" style={{ padding: 14, borderLeft: `4px solid ${botShare >= 50 ? 'var(--danger)' : botShare > 0 ? 'var(--orange)' : 'var(--green)'}` }}>
                  <div className="flex items-center gap-3 cursor-pointer" onClick={() => setExpandedPair(open ? null : o.other_id)}>
                    {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                    <Link to={`/streamer/${o.login}`} className="font-bold" style={{ color: 'var(--purple)' }}
                      onClick={(e) => e.stopPropagation()}>
                      {o.display_name}
                    </Link>
                    <span className="tag">{o.shared_count}+ общих</span>
                    {o.bots_among > 0 && (
                      <span className="tag" style={{ color: '#ff6600' }}>ботов среди них: {o.bots_among} ({botShare}%)</span>
                    )}
                    <span className="text-xs text-muted" style={{ marginLeft: 'auto' }}>{open ? 'свернуть' : 'показать юзеров'}</span>
                  </div>
                  {open && (
                    <div style={{ marginTop: 12, overflowX: 'auto' }}>
                      <table className="table">
                        <thead>
                          <tr><th>Пользователь</th><th>Здесь</th><th>Там</th><th>Бот-скор</th><th>Последний раз</th></tr>
                        </thead>
                        <tbody>
                          {o.users.map((u) => (
                            <tr key={u.user_id}>
                              <td>
                                <Link to={`/user/${u.user_id}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>{u.display_name}</Link>
                                <div className="text-xs text-dim">@{u.login}</div>
                              </td>
                              <td>{u.msgs_here}</td>
                              <td>{u.msgs_there}</td>
                              <td><BotScoreBadge score={u.bot_score} /></td>
                              <td className="text-xs text-muted">{new Date(u.last_seen + 'Z').toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Silent lurkers: NAMES-based presence */}
      <div className="glass mb-4" style={{ padding: 20 }}>
        <h2 className="mb-2" style={{ fontSize: 18, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 8 }}>
          <Ghost size={18} /> Молчаливые зрители
        </h2>
        <p className="text-xs text-muted mb-4">
          Видны по юзерлисту чата (IRC NAMES), а не по сообщениям — это ~90% аудитории.
          «Молчаливый мигрант» = сидит в нескольких чатах и ни разу ничего не написал.
          Сервисные боты (Fossabot, Nightbot и т.п.) исключены.
        </p>

        {/* Per-channel silent stats */}
        {silentStats?.stats?.length > 0 && (
          <div className="flex gap-2 mb-4" style={{ flexWrap: 'wrap' }}>
            {silentStats.stats.filter((s) => s.is_live).map((s) => (
              <div key={s.streamer_id} className="stat-mini" title={`${s.present_total} в юзерлисте · писали ${s.chatters}`}>
                <Eye size={14} style={{ color: 'var(--purple)' }} />
                <span className="font-bold">{s.snapshot_size ?? s.present_total}</span>
                <span className="text-xs text-dim">{s.display_name} · молчат {s.silent_pct}%</span>
              </div>
            ))}
            {!silentStats.stats.some((s) => s.is_live) && (
              <span className="text-xs text-muted">Нет стримов в эфире — юзерлисты не собираются</span>
            )}
          </div>
        )}

        {!silent ? (
          <div className="skeleton" style={{ height: 160 }} />
        ) : silent.travelers.length === 0 ? (
          <div className="empty-state" style={{ padding: 30 }}>
            <Users size={40} />
            <p>Молчаливых мигрантов не найдено</p>
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr><th>Логин</th><th>Каналов</th><th>Снимков присутствия</th><th>Писал?</th><th>Где сидит</th></tr>
              </thead>
              <tbody>
                {silent.travelers.map((t) => (
                  <tr key={t.login}>
                    <td className="font-bold">{t.login}</td>
                    <td style={{ fontWeight: 700, color: t.channels >= 5 ? 'var(--danger)' : 'var(--text)' }}>{t.channels}</td>
                    <td>{t.samples}</td>
                    <td>
                      {t.ever_wrote
                        ? <span className="tag">писал где-то</span>
                        : <span className="tag" style={{ color: '#ff6600' }}>ни разу не писал</span>}
                    </td>
                    <td>
                      <div className="flex gap-1" style={{ flexWrap: 'wrap' }}>
                        {t.channel_list.map((c) => (
                          <span key={c.streamer_id} className="tag" title={`с ${new Date(c.first_seen + 'Z').toLocaleTimeString('ru-RU')}`}>{c.display_name}</span>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Travelers */}
      <div className="glass" style={{ padding: 20 }}>
        <h2 className="mb-2" style={{ fontSize: 18, fontWeight: 700 }}>
          <RefreshCw size={18} style={{ display: 'inline', marginRight: 6, verticalAlign: 'middle' }} />
          Мигранты — ходят по многим каналам
        </h2>
        <p className="text-xs text-muted mb-4">Активны в 3+ отслеживаемых чатах за период. Чем больше каналов и выше бот-скор — тем вероятнее бот-ферма.</p>
        {!travelers ? (
          <TableSkeletonInline />
        ) : travelers.travelers.length === 0 ? (
          <div className="empty-state" style={{ padding: 30 }}><Users size={40} /><p>Мигрантов не найдено — хороший знак</p></div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr><th>Пользователь</th><th>Каналов</th><th>Сообщений</th><th>Бот-скор</th><th>Где замечен</th></tr>
              </thead>
              <tbody>
                {travelers.travelers.map((t) => (
                  <tr key={t.user_id}>
                    <td>
                      <Link to={`/user/${t.user_id}`} style={{ color: 'var(--purple)', fontWeight: 600 }}>{t.display_name}</Link>
                      <div className="text-xs text-dim">@{t.login}</div>
                    </td>
                    <td style={{ fontWeight: 700, color: t.channels >= 5 ? 'var(--danger)' : 'var(--text)' }}>{t.channels}</td>
                    <td>{t.messages}</td>
                    <td><BotScoreBadge score={t.bot_score} /></td>
                    <td>
                      <div className="flex gap-1" style={{ flexWrap: 'wrap' }}>
                        {t.channel_list.map((c) => (
                          <span key={c.streamer_id} className="tag" title={`${c.messages} сообщений`}>{c.display_name}</span>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

function TableSkeletonInline() {
  return <div className="skeleton" style={{ height: 160 }} />
}

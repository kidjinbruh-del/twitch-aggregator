import { useState, useEffect, useCallback, useRef } from 'react'
import { Link } from 'react-router-dom'
import { Users, Search, ChevronLeft, ChevronRight, RefreshCw, Ghost, Bot, Baby } from 'lucide-react'
import { api } from '../api/client'
import { useDebounce, formatCount, parseUtc } from '../hooks/useUtils'
import BotScoreBadge from '../components/BotScoreBadge'

const FILTERS = [
  { key: 'all', label: 'Все' },
  { key: 'silent', label: 'Молчаливые', icon: Ghost },
  { key: 'bots', label: 'Боты', icon: Bot },
  { key: 'fresh', label: 'Новые акки (<90д)', icon: Baby },
]

const SORTS = [
  { key: 'recent', label: 'Недавние' },
  { key: 'messages', label: 'По сообщениям' },
  { key: 'created', label: 'По дате регистрации' },
  { key: 'score', label: 'По бот-скору' },
]

function fmtAge(iso) {
  const d = parseUtc(iso)
  if (!d || isNaN(d.getTime())) return null
  const days = Math.floor((Date.now() - d.getTime()) / 86400000)
  return days
}

export default function Viewers() {
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState('all')
  const [sort, setSort] = useState('recent')
  const [streamerId, setStreamerId] = useState('')
  const [streamers, setStreamers] = useState([])
  const [data, setData] = useState(null)
  const [page, setPage] = useState(0)
  const [enrichInfo, setEnrichInfo] = useState(null)
  const debouncedQ = useDebounce(q, 350)
  const PAGE_SIZE = 60

  useEffect(() => {
    api.listStreamers().then(setStreamers).catch(() => {})
  }, [])

  const load = useCallback(() => {
    const params = {
      filter,
      sort,
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    }
    if (debouncedQ.trim()) params.q = debouncedQ.trim()
    if (streamerId) params.streamer_id = streamerId
    api.getViewers(params).then(setData).catch(() => {})
  }, [filter, sort, page, debouncedQ, streamerId])

  useEffect(() => { load() }, [load])
  useEffect(() => { setPage(0) }, [filter, debouncedQ, streamerId, sort])

  // Progressive profile enrichment: fill missing registration dates from Twitch
  const enrichTimer = useRef(null)
  useEffect(() => {
    async function tick() {
      if (!data?.viewers?.length) return
      const missing = data.viewers.some((v) => !v.account_created_at)
      if (!missing && !enrichInfo?.remaining) return
      try {
        const res = await api.enrichUsers(15)
        setEnrichInfo(res)
        if (res.enriched > 0) load()
      } catch { /* ignore */ }
    }
    enrichTimer.current = setInterval(tick, 20000)
    tick()
    return () => clearInterval(enrichTimer.current)
  }, [data, load]) // eslint-disable-line react-hooks/exhaustive-deps

  const pages = data ? Math.max(1, Math.ceil(data.total_known / PAGE_SIZE)) : 1

  return (
    <div className="main-content">
      <h1 className="page-title">
        <Users size={28} /> Зрители
      </h1>
      <p className="text-sm text-dim mb-4" style={{ maxWidth: 860 }}>
        Все зрители, замеченные в отслеживаемых чатах — включая молчаливых.
        Даты регистрации подтягиваются из Twitch автоматически; колонка «Где сейчас»
        показывает каналы, где юзер сидит прямо сейчас.
      </p>

      {/* Filters */}
      <div className="glass mb-4" style={{ padding: 16 }}>
        <div className="flex gap-3" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
          <div className="search-container" style={{ maxWidth: 260 }}>
            <Search size={16} className="search-icon" />
            <input className="search-input" placeholder="Никнейм…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <select className="search-input" style={{ width: 'auto', minWidth: 180, paddingLeft: 12 }}
            value={streamerId} onChange={(e) => setStreamerId(e.target.value)}>
            <option value="">Все стримеры</option>
            {streamers.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
          </select>
          <select className="search-input" style={{ width: 'auto', minWidth: 170, paddingLeft: 12 }}
            value={sort} onChange={(e) => setSort(e.target.value)}>
            {SORTS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
          </select>
          <div className="flex gap-2" style={{ flexWrap: 'wrap' }}>
            {FILTERS.map((f) => {
              const Icon = f.icon
              return (
                <button key={f.key} className={`btn btn-sm ${filter === f.key ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setFilter(f.key)}>
                  {Icon && <Icon size={13} />} {f.label}
                </button>
              )
            })}
          </div>
          <button className="btn btn-ghost btn-sm btn-icon" style={{ marginLeft: 'auto' }} onClick={load} title="Обновить">
            <RefreshCw size={14} />
          </button>
        </div>
        {enrichInfo && (
          <div className="text-xs text-muted mt-3">
            Обогащение профилей из Twitch: осталось без даты регистрации ≈ {formatCount(enrichInfo.remaining)}
            {enrichInfo.remaining > 0 && ' — заполняется в фоне'}
          </div>
        )}
      </div>

      {/* Table */}
      <div className="glass" style={{ padding: 20 }}>
        {!data ? (
          <div className="skeleton" style={{ height: 400 }} />
        ) : data.viewers.length === 0 ? (
          <div className="empty-state"><Users size={48} /><p>Никого не найдено по этим фильтрам</p></div>
        ) : (
          <>
            <div style={{ overflowX: 'auto' }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Зритель</th>
                    <th>Регистрация</th>
                    <th>Сообщений</th>
                    <th>Каналов</th>
                    <th>Бот-скор</th>
                    <th>Где сейчас</th>
                    <th>Последний раз</th>
                  </tr>
                </thead>
                <tbody>
                  {data.viewers.map((v) => {
                    const age = fmtAge(v.account_created_at)
                    const fresh = age !== null && age < 90
                    return (
                      <tr key={v.user_id}>
                        <td>
                          <Link to={`/user/${v.user_id}`} className="flex items-center gap-2" style={{ textDecoration: 'none', color: 'inherit' }}>
                            {v.avatar
                              ? <img src={v.avatar} alt="" style={{ width: 30, height: 30, borderRadius: '50%', objectFit: 'cover' }} />
                              : <div style={{ width: 30, height: 30, borderRadius: '50%', background: 'var(--bg-3)' }} />}
                            <div>
                              <div style={{ fontWeight: 600, fontSize: 13 }}>{v.display_name}</div>
                              <div className="text-xs text-dim">@{v.login}</div>
                            </div>
                          </Link>
                        </td>
                        <td className="text-sm">
                          {v.account_created_at
                            ? <>
                                {new Date(v.account_created_at + 'Z').toLocaleDateString('ru-RU')}
                                <div className="text-xs text-muted">{age} дн. назад{fresh && <span style={{ color: 'var(--orange)' }}> · свежий</span>}</div>
                              </>
                            : <span className="text-xs text-muted">— обогащается…</span>}
                        </td>
                        <td style={{ fontWeight: v.ever_wrote ? 700 : 400, color: v.ever_wrote ? 'var(--text)' : 'var(--text-muted)' }}>{formatCount(v.total_messages)}</td>
                        <td>{v.total_channels}</td>
                        <td><BotScoreBadge score={v.bot_score} /></td>
                        <td>
                          {v.where_now.length > 0 ? (
                            <div className="flex gap-1" style={{ flexWrap: 'wrap' }}>
                              {v.where_now.map((c) => <span key={c} className="tag" style={{ color: 'var(--red)' }}>● {c}</span>)}
                            </div>
                          ) : <span className="text-xs text-muted">офлайн</span>}
                        </td>
                        <td className="text-xs text-dim">
                          {v.last_seen ? new Date(v.last_seen + 'Z').toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—'}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>

            {/* Pagination */}
            <div className="flex items-center justify-between mt-4">
              <span className="text-sm text-dim">Страница {page + 1} из {pages}</span>
              <div className="flex gap-2">
                <button className="btn btn-ghost btn-sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
                  <ChevronLeft size={14} /> Назад
                </button>
                <button className="btn btn-ghost btn-sm" disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>
                  Вперёд <ChevronRight size={14} />
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

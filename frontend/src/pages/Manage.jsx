import { useState, useEffect, useCallback } from 'react'
import {
  Plus, Trash2, Pause, Play, RefreshCw, Settings, Link2, Clock,
} from 'lucide-react'
import { api } from '../api/client'
import { formatDateTime } from '../hooks/useUtils'
import { TableSkeleton } from '../components/Skeleton'
import { useAutoRefresh } from '../hooks/useAutoRefresh'

export default function Manage() {
  const [streamers, setStreamers] = useState(null)
  const [input, setInput] = useState('')
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    try {
      const data = await api.listStreamers()
      setStreamers(data)
    } catch (err) {
      setError(err.message)
    }
  }, [])

  useEffect(() => { load() }, [load])
  useAutoRefresh(load, 10000)

  async function handleAdd() {
    if (!input.trim()) return
    setAdding(true)
    setError(null)
    try {
      await api.addStreamer(input.trim())
      setInput('')
      await load()
    } catch (err) {
      setError(err.message)
    } finally {
      setAdding(false)
    }
  }

  async function handleDelete(id, name) {
    if (!confirm(`Удалить ${name} из отслеживаемых?`)) return
    try {
      await api.deleteStreamer(id)
      await load()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handlePause(id, paused) {
    try {
      await api.updateStreamer(id, { is_paused: !paused })
      await load()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleInterval(id, interval) {
    try {
      await api.updateStreamer(id, { poll_interval: interval })
    } catch (err) {
      setError(err.message)
    }
  }

  async function handlePoll(id) {
    try {
      await api.pollStreamer(id)
      await load()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="main-content">
      <h1 className="page-title">
        <Settings size={28} /> Управление отслеживанием
      </h1>

      {error && (
        <div className="glass mb-4" style={{ padding: 16, borderColor: 'var(--red)', color: 'var(--red)' }}>
          {error}
        </div>
      )}

      {/* Add streamer */}
      <div className="glass mb-4" style={{ padding: 20 }}>
        <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
          <Plus size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
          Добавить стримера
        </h2>
        <div className="flex gap-2" style={{ flexWrap: 'wrap' }}>
          <div className="search-container" style={{ maxWidth: '100%', flex: 1 }}>
            <Link2 size={18} className="search-icon" />
            <input
              className="search-input"
              placeholder="twitch.tv/username или просто username..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleAdd()}
              disabled={adding}
            />
          </div>
          <button className="btn btn-primary" onClick={handleAdd} disabled={adding || !input.trim()}>
            {adding ? 'Добавление...' : <><Plus size={16} /> Добавить</>}
          </button>
        </div>
        <p className="text-sm text-muted mt-2">
          Введите URL канала (twitch.tv/имя) или юзернейм. Стример будет проверен на существование.
        </p>
      </div>

      {/* Streamers list */}
      <div className="glass" style={{ padding: 20 }}>
        <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
          Отслеживаемые ({streamers?.length || 0})
        </h2>
        {streamers ? (
          streamers.length > 0 ? (
            <div style={{ overflowX: 'auto' }}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Стример</th>
                    <th>Статус</th>
                    <th>Интервал</th>
                    <th>Пауза</th>
                    <th>Последняя проверка</th>
                    <th>Действия</th>
                  </tr>
                </thead>
                <tbody>
                  {streamers.map((s) => (
                    <tr key={s.id}>
                      <td>
                        <div className="flex items-center gap-2">
                          <img src={s.profile_image_url} alt="" style={{ width: 28, height: 28, borderRadius: '50%' }} onError={(e) => { e.target.style.visibility = 'hidden' }} />
                          <div>
                            <div className="font-bold">{s.display_name}</div>
                            <div className="text-xs text-muted">{s.login}</div>
                          </div>
                        </div>
                      </td>
                      <td>
                        {s.is_live ? (
                          <span className="live-badge">LIVE</span>
                        ) : (
                          <span className="text-muted text-sm">Офлайн</span>
                        )}
                      </td>
                      <td>
                        <select
                          value={s.poll_interval}
                          onChange={(e) => handleInterval(s.id, Number(e.target.value))}
                          className="text-sm"
                          style={{ background: 'var(--surface)', color: 'var(--text)', border: '1px solid var(--border)', borderRadius: 4, padding: '2px 6px' }}
                        >
                          <option value={30}>30с</option>
                          <option value={60}>1мин</option>
                          <option value={300}>5мин</option>
                          <option value={600}>10мин</option>
                        </select>
                      </td>
                      <td>
                        <div
                          className={`toggle ${!s.is_paused ? 'on' : ''}`}
                          onClick={() => handlePause(s.id, s.is_paused)}
                          title={s.is_paused ? 'Возобновить' : 'Пауза'}
                        />
                      </td>
                      <td className="text-sm text-dim">{formatDateTime(s.last_checked_at)}</td>
                      <td>
                        <div className="flex gap-2">
                          <button className="btn btn-icon btn-ghost btn-sm" onClick={() => handlePoll(s.id)} title="Проверить сейчас">
                            <RefreshCw size={14} />
                          </button>
                          <button className="btn btn-icon btn-ghost btn-sm" onClick={() => handlePause(s.id, s.is_paused)} title={s.is_paused ? 'Возобновить' : 'Пауза'}>
                            {s.is_paused ? <Play size={14} /> : <Pause size={14} />}
                          </button>
                          <button className="btn btn-icon btn-danger btn-sm" onClick={() => handleDelete(s.id, s.display_name)} title="Удалить">
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">
              <Settings size={48} />
              <p>Нет отслеживаемых стримеров. Добавьте через форму выше или через поиск.</p>
            </div>
          )
        ) : (
          <TableSkeleton rows={5} />
        )}
      </div>
    </div>
  )
}
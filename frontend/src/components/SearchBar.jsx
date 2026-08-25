import { useState, useEffect, useRef } from 'react'
import { Search, X, Plus, Check } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { useDebounce, formatCount } from '../hooks/useUtils'

export default function SearchBar() {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [loading, setLoading] = useState(false)
  const [open, setOpen] = useState(false)
  const [highlight, setHighlight] = useState(-1)
  const containerRef = useRef(null)
  const navigate = useNavigate()
  const debouncedQuery = useDebounce(query, 300)

  // Fetch results when debounced query changes
  useEffect(() => {
    if (debouncedQuery.trim().length < 1) {
      setResults([])
      setOpen(false)
      return
    }
    let cancelled = false
    setLoading(true)
    api.search(debouncedQuery)
      .then((data) => {
        if (cancelled) return
        setResults(data)
        setOpen(true)
        setHighlight(-1)
      })
      .catch(() => { if (!cancelled) { setResults([]); setOpen(false) } })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [debouncedQuery])

  // Close on Escape or click outside
  useEffect(() => {
    function handleKey(e) {
      if (e.key === 'Escape') { setOpen(false); setQuery('') }
    }
    function handleClick(e) {
      if (containerRef.current && !containerRef.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('keydown', handleKey)
    document.addEventListener('mousedown', handleClick)
    return () => {
      document.removeEventListener('keydown', handleKey)
      document.removeEventListener('mousedown', handleClick)
    }
  }, [])

  // Keyboard navigation
  function handleKeyDown(e) {
    if (!open || results.length === 0) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setHighlight((h) => Math.min(h + 1, results.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setHighlight((h) => Math.max(h - 1, 0))
    } else if (e.key === 'Enter' && highlight >= 0) {
      e.preventDefault()
      selectResult(results[highlight])
    }
  }

  function selectResult(r) {
    setOpen(false)
    setQuery('')
    setResults([])
    navigate(`/streamer/${r.login}`)
  }

  async function handleAdd(e, login) {
    e.stopPropagation()
    try {
      await api.addStreamer(login)
      // refresh results to show as tracked
      const data = await api.search(debouncedQuery)
      setResults(data)
    } catch (err) {
      console.error('Add failed:', err)
    }
  }

  return (
    <div className="search-container" ref={containerRef}>
      <Search size={18} className="search-icon" />
      <input
        className="search-input"
        type="text"
        placeholder="Поиск стримера на Twitch..."
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={handleKeyDown}
        onFocus={() => results.length > 0 && setOpen(true)}
      />
      {query && (
        <button
          onClick={() => { setQuery(''); setResults([]); setOpen(false) }}
          style={{ position: 'absolute', right: 10, top: '50%', transform: 'translateY(-50%)', color: 'var(--text-muted)' }}
        >
          <X size={16} />
        </button>
      )}
      {open && (
        <div className="search-dropdown glass">
          {loading && (
            <div style={{ padding: 16, textAlign: 'center' }} className="text-muted text-sm">
              Поиск...
            </div>
          )}
          {!loading && results.length === 0 && (
            <div style={{ padding: 16, textAlign: 'center' }} className="text-muted text-sm">
              Ничего не найдено
            </div>
          )}
          {!loading && results.map((r, i) => (
            <div
              key={r.twitch_id || r.login}
              className="search-item"
              style={{ background: i === highlight ? 'var(--glass-hover)' : '' }}
              onClick={() => selectResult(r)}
              onMouseEnter={() => setHighlight(i)}
            >
              {r.avatar ? (
                <img src={r.avatar} alt={r.display_name} onError={(e) => { e.target.style.display = 'none' }} />
              ) : (
                <div style={{ width: 36, height: 36, borderRadius: '50%', background: 'var(--bg-3)' }} />
              )}
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="flex items-center gap-2">
                  {r.is_live && <span className="si-live-dot" />}
                  <span className="si-name">{r.display_name}</span>
                </div>
                <div className="si-meta">
                  {r.is_live
                    ? `${r.game || '—'} · ${formatCount(r.viewers)} зрителей`
                    : `${formatCount(r.followers)} подписчиков`}
                </div>
              </div>
              {r.is_tracked ? (
                <Check size={16} style={{ color: 'var(--green)' }} />
              ) : (
                <button className="btn btn-ghost btn-sm" onClick={(e) => handleAdd(e, r.login)} title="Добавить в отслеживаемые">
                  <Plus size={14} /> Добавить
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
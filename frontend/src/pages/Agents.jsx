import { useState, useEffect, useCallback } from 'react'
import { Link } from 'react-router-dom'
import { Sparkles, Bot, Cpu, Play, ShieldCheck, ShieldAlert, Users2, Radio } from 'lucide-react'
import { api } from '../api/client'
import { useWebSocket } from '../hooks/useWebSocket'
import BotScoreBadge from '../components/BotScoreBadge'

const VERDICTS = {
  organic:    { label: 'Органика', color: '#00c7b0' },
  suspicious: { label: 'Подозрительно', color: '#ffaa00' },
  likely:     { label: 'Вероятна накрутка', color: '#ff6600' },
  confirmed:  { label: 'Подтверждена накрутка', color: '#c4001d' },
}

const CAT_LABELS = {
  timeseries:       '1. Динамика зрителей',
  chat_behaviour:   '2. Поведение чата',
  account_forensics:'3. Форензика аккаунтов',
  network_farms:    '4. Сетевой анализ / фермы',
  lexicon:          '5. Лексические шаблоны',
}

export default function Agents() {
  const [status, setStatus] = useState(null)
  const [streamers, setStreamers] = useState([])
  const [selected, setSelected] = useState('')
  const [report, setReport] = useState(null)
  const [running, setRunning] = useState(false)
  const [farms, setFarms] = useState(null)
  const [flags, setFlags] = useState([])

  useEffect(() => {
    api.getAgentsStatus().then(setStatus).catch(() => {})
    api.listStreamers().then((s) => {
      setStreamers(s)
      if (s.length) setSelected(String(s[0].id))
    }).catch(() => {})
  }, [])

  const loadFarms = useCallback(() => {
    api.getFarms(30, 4).then(setFarms).catch(() => {})
  }, [])
  useEffect(() => { loadFarms() }, [loadFarms])

  // Live sentinel flags
  useWebSocket((event) => {
    if (event.type === 'agent_flag') {
      setFlags((prev) => [event.payload, ...prev].slice(0, 30))
    }
  })

  async function runInvestigation() {
    if (!selected || running) return
    setRunning(true)
    setReport(null)
    try {
      setReport(await api.investigate(Number(selected), 24, 7))
    } catch (e) {
      console.error(e)
    } finally {
      setRunning(false)
    }
  }

  return (
    <div className="main-content">
      <h1 className="page-title"><Sparkles size={28} /> Агенты анализа</h1>

      {/* Status strip */}
      <div className="glass mb-4" style={{ padding: 16 }}>
        <div className="flex gap-2" style={{ flexWrap: 'wrap' }}>
          {(status?.statistical_agents || []).map((a) => (
            <span key={a.id} className="stat-mini">
              <Cpu size={13} style={{ color: 'var(--green)' }} />
              {a.name}
            </span>
          ))}
          <span className="stat-mini">
            <Bot size={13} style={{ color: status?.llm?.available ? 'var(--purple)' : 'var(--text-muted)' }} />
            LLM: {status?.llm?.available ? status.llm.model : 'недоступен'}
          </span>
        </div>
        {!status && <div className="skeleton mt-4" style={{ height: 20 }} />}
      </div>

      {/* Investigation */}
      <div className="glass mb-4" style={{ padding: 20 }}>
        <div className="flex gap-3 mb-4" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
          <h2 className="m-0" style={{ fontSize: 18, fontWeight: 700 }}>Расследование стримера</h2>
          <select className="search-input" style={{ width: 'auto', minWidth: 200, paddingLeft: 12 }}
            value={selected} onChange={(e) => setSelected(e.target.value)}>
            {streamers.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
          </select>
          <button className="btn btn-primary btn-sm" onClick={runInvestigation} disabled={running || !selected}>
            <Play size={14} /> {running ? 'Агенты работают… (до минуты)' : 'Запустить всех агентов'}
          </button>
        </div>

        {!report ? (
          running
            ? <div className="empty-state" style={{ padding: 30 }}><Sparkles size={36} /><p>Семь агентов собирают улики…</p></div>
            : <p className="text-sm text-dim m-0">Выберите стримера и запустите полный набор агентов: временные ряды,
              чат-поведение против базлайна, форензика аккаунтов, поиск ферм, лексические шаблоны.</p>
        ) : (
          <>
            {/* Verdict */}
            <div className="glass mb-4" style={{ padding: 18, borderLeft: `5px solid ${report.verdict_color}` }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
                {report.verdict === 'organic'
                  ? <ShieldCheck size={26} style={{ color: report.verdict_color }} />
                  : <ShieldAlert size={26} style={{ color: report.verdict_color }} />}
                <span style={{ fontSize: 20, fontWeight: 800, color: report.verdict_color }}>
                  {VERDICTS[report.verdict]?.label || report.verdict}
                </span>
                <span className="text-sm text-dim">{report.display_name} · сработало категорий: {report.categories_hit}/5</span>
              </div>
            </div>

            {/* Categories checklist */}
            <div className="grid grid-stats mb-4">
              {Object.entries(report.categories).map(([key, cat]) => (
                <div key={key} className="glass" style={{
                  padding: 14,
                  borderLeft: `4px solid ${cat.hit ? 'var(--danger)' : 'var(--green)'}`,
                }}>
                  <div style={{ fontWeight: 700, fontSize: 13 }}>{CAT_LABELS[key] || key}</div>
                  <div className="text-xs text-dim" style={{ marginTop: 4 }}>
                    {cat.hit ? '⚠️ УЛИКИ ЕСТЬ' : '✓ чисто'}
                  </div>
                  {cat.evidence?.length > 0 && (
                    <ul className="text-xs text-muted mt-2" style={{ paddingLeft: 16, margin: '6px 0 0' }}>
                      {cat.evidence.slice(0, 3).map((ev, i) => <li key={i}>{String(ev).slice(0, 120)}</li>)}
                    </ul>
                  )}
                </div>
              ))}
            </div>

            {/* LLM dossier */}
            {report.llm?.dossier && (
              <div className="glass mb-4" style={{ padding: 18, borderColor: 'var(--purple)' }}>
                <div className="font-bold text-sm mb-2">🤖 Досье от {report.llm.model}</div>
                <div style={{ whiteSpace: 'pre-wrap', fontSize: 14, lineHeight: 1.6 }}>{report.llm.dossier}</div>
              </div>
            )}
            {status?.llm?.available === false && (
              <p className="text-xs text-muted mb-0">LLM недоступен — нарратив-досье пропущено (статистика полная).</p>
            )}

            {/* Touching farms */}
            {report.evidence_blocks.touching_farms?.length > 0 && (
              <div className="mb-4">
                <h3 className="text-sm font-bold mb-2">Фермы, задевающие канал</h3>
                {report.evidence_blocks.touching_farms.map((f) => (
                  <div key={f.case_id} className="glass mb-2" style={{ padding: 12, borderLeft: '4px solid var(--danger)' }}>
                    <b>{f.case_id}</b> · {f.size} аккаунтов · сигналы: {f.signals.join(', ') || '—'}
                    <div className="text-xs text-dim">примеры: {f.members_sample.slice(0, 8).join(', ')}</div>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>

      <div className="grid grid-2">
        {/* Farms */}
        <div className="glass" style={{ padding: 20 }}>
          <div className="flex items-center justify-between mb-4">
            <h2 className="m-0" style={{ fontSize: 18, fontWeight: 700, display: 'flex', gap: 8, alignItems: 'center' }}>
              <Users2 size={18} /> Фермы ботов
            </h2>
            <button className="btn btn-icon btn-ghost btn-sm" onClick={loadFarms} title="Обновить">⟳</button>
          </div>
          {!farms ? (
            <div className="skeleton" style={{ height: 200 }} />
          ) : farms.farms.length === 0 ? (
            <div className="empty-state" style={{ padding: 30 }}><Users2 size={36} /><p>Ферм не обнаружено</p></div>
          ) : (
            <div style={{ maxHeight: 380, overflowY: 'auto' }}>
              {farms.farms.map((f) => (
                <div key={f.case_id} className="glass mb-2" style={{
                  padding: 12,
                  borderLeft: `4px solid ${f.signals.length >= 2 ? 'var(--danger)' : 'var(--orange)'}`,
                }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <b>{f.case_id}</b>
                    <BotScoreBadge score={f.avg_bot_score} />
                  </div>
                  <div className="text-xs text-dim">
                    {f.size} аккаунтов · каналов задето: {f.channels_count} · без аватарки: {Math.round(f.no_avatar_share * 100)}%
                  </div>
                  <div className="text-xs text-muted">сигналы: {f.signals.join(', ') || '—'}</div>
                  <div className="text-xs text-dim" style={{ marginTop: 4 }}>
                    {f.members_sample.slice(0, 10).join(', ')}{f.size > 10 ? ' …' : ''}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Sentinel live flags */}
        <div className="glass live-feed-panel" style={{ padding: 20 }}>
          <div className="flex items-center gap-3 mb-4">
            <Radio size={18} style={{ color: 'var(--red)' }} />
            <h2 className="m-0" style={{ fontSize: 18, fontWeight: 700 }}>Часовой · живые флаги</h2>
          </div>
          {flags.length === 0 ? (
            <div className="empty-state" style={{ padding: 40 }}>
              <Sparkles size={34} />
              <p>Пока тихо. Флаги появятся здесь в реальном времени.</p>
            </div>
          ) : (
            <div style={{ maxHeight: 380, overflowY: 'auto' }}>
              {flags.map((f, i) => (
                <Link key={i} to={`/streamer/${f.streamer_login}`} className="feed-item"
                  style={{ textDecoration: 'none', color: 'inherit' }}>
                  <span className="feed-accent" style={{ background: f.kind === 'burst' ? 'var(--orange)' : 'var(--danger)' }} />
                  <div style={{ flex: 1 }}>
                    <div className="feed-text"><b>#{f.streamer_login}</b> — {f.detail}</div>
                    <div className="text-xs text-muted">
                      {new Date(f.ts + 'Z').toLocaleTimeString('ru-RU')} · агент «Часовой»
                    </div>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

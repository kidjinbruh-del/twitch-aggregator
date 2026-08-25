import { useState, useEffect, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { 
  Bot, Network, Clock, MessageSquare, UserCheck, Monitor,
  AlertTriangle, ShieldAlert, Activity, TrendingUp, ArrowLeft, RefreshCw,
  Zap, EyeOff, Hash, Copy, BarChart3
} from 'lucide-react'
import { api } from '../api/client'
import { formatCount, formatDateTime } from '../hooks/useUtils'
import BotScoreBadge, { getBotColor } from '../components/BotScoreBadge'
import { LineSkeleton } from '../components/Skeleton'
import { useAutoRefresh } from '../hooks/useAutoRefresh'

const RISK_COLORS = {
  HIGH: '#ff0033',
  MEDIUM: '#ffaa00',
  LOW: '#00cc44',
}

export default function BotReport() {
  const { streamerId } = useParams()
  const [report, setReport] = useState(null)
  const [streamer, setStreamer] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const streamers = await api.listStreamers()
      const s = streamers.find((x) => x.id === parseInt(streamerId))
      setStreamer(s)
      const r = await api.getBotReport(parseInt(streamerId))
      setReport(r)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [streamerId])

  useEffect(() => { load() }, [load])
  // The full report is expensive server-side — refresh once a minute
  useAutoRefresh(load, 60000)

  if (loading) {
    return (
      <div className="main-content">
        <h1 className="page-title"><Bot size={28} /> Отчёт по ботам</h1>
        <LineSkeleton height={400} />
      </div>
    )
  }

  if (error) {
    return (
      <div className="main-content">
        <div className="empty-state">
          <AlertTriangle size={48} />
          <p style={{ color: 'var(--red)' }}>{error}</p>
        </div>
      </div>
    )
  }

  if (!report) return null

  const cats = report.categories || {}
  const risk = report.overall_risk || {}
  const riskColor = RISK_COLORS[risk.risk_level] || 'var(--text-dim)'

  return (
    <div className="main-content">
      <Link to={streamer ? `/streamer/${streamer.login}` : '/'} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--purple)', marginBottom: 16, fontSize: 14 }}>
        <ArrowLeft size={16} /> Назад к стримеру
      </Link>

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12, marginBottom: 16 }}>
        <h1 className="page-title" style={{ margin: 0 }}>
          <Bot size={28} /> Отчёт по ботам
          {streamer && <span style={{ color: 'var(--text-dim)', fontSize: 18, marginLeft: 8 }}>— {streamer.display_name}</span>}
        </h1>
        <button className="btn btn-ghost btn-sm" onClick={() => { setLoading(true); load() }}>
          <RefreshCw size={14} /> Обновить
        </button>
      </div>

      {/* Overall Risk Banner */}
      <div className="glass mb-4" style={{ padding: 20, borderLeft: `4px solid ${riskColor}` }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <ShieldAlert size={28} style={{ color: riskColor }} />
          <div>
            <div style={{ fontSize: 24, fontWeight: 800, color: riskColor }}>
              {risk.risk_level === 'HIGH' ? 'ВЫСОКИЙ РИСК' : risk.risk_level === 'MEDIUM' ? 'СРЕДНИЙ РИСК' : 'НИЗКИЙ РИСК'}
            </div>
            <div style={{ fontSize: 14, color: 'var(--text-dim)' }}>
              Обнаружено {risk.factor_count} факторов риска
            </div>
          </div>
          <div style={{ flex: 1 }} />
          <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>
            Отчёт от {formatDateTime(report.generated_at)}
          </div>
        </div>
        {risk.risk_factors?.length > 0 && (
          <div style={{ marginTop: 12, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {risk.risk_factors.map((f, i) => (
              <span key={i} style={{
                padding: '4px 10px', borderRadius: 8,
                background: `${riskColor}15`, border: `1px solid ${riskColor}44`,
                color: riskColor, fontSize: 13,
              }}>
                <AlertTriangle size={12} style={{ display: 'inline', marginRight: 4 }} />
                {f}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* 5 Categories Grid */}
      <div className="grid grid-2 mb-4">
        {/* Category 1: Network & Technical */}
        <CategoryCard
          icon={Network}
          title="1. Сетевые метрики"
          color="#00ccff"
          data={cats.network_proxy}
          items={[
            { label: 'Всего пользователей', value: (d) => d?.total_users || 0 },
            { label: 'Без цвета ника', value: (d) => `${d?.no_color || 0} (${d?.no_color_pct || 0}%)` },
            { label: 'Без бейджей', value: (d) => `${d?.no_badges || 0} (${d?.no_badges_pct || 0}%)` },
            { label: 'Неавторизованные', value: (d) => `${d?.unauthenticated || 0} (${d?.unauth_pct || 0}%)`, highlight: (d) => d?.unauth_pct > 70 },
          ]}
        />

        {/* Category 2: Time-Series Patterns */}
        <CategoryCard
          icon={Clock}
          title="2. Временные паттерны"
          color="#ffaa00"
          data={cats.time_patterns}
          items={[
            { label: 'Снапшотов', value: (d) => d?.snapshot_count || 0 },
            { label: 'Скачков онлайна', value: (d) => d?.spike_count || 0, highlight: (d) => d?.spike_count > 0 },
            { label: 'Естественный спад ночью', value: (d) => d?.nighttime_decline?.has_natural_decline ? 'Да' : 'НЕТ', highlight: (d) => !d?.nighttime_decline?.has_natural_decline },
            { label: 'Падение ночью', value: (d) => `${d?.nighttime_decline?.night_drop_pct || 0}%` },
          ]}
        />

        {/* Category 3: Chat Analytics */}
        <CategoryCard
          icon={MessageSquare}
          title="3. Аналитика чата"
          color="#9146ff"
          data={cats.chat_analytics}
          items={[
            { label: 'Сообщений в секунду', value: (d) => d?.mps_stats?.mps || 0, highlight: (d) => d?.mps_stats?.mps > 2 },
            { label: 'Уникальных фраз', value: (d) => d?.mps_stats?.unique_phrases || 0 },
            { label: 'Уникальность', value: (d) => `${((d?.mps_stats?.unique_ratio || 0) * 100).toFixed(0)}%`, highlight: (d) => d?.mps_stats?.unique_ratio < 0.3 },
            { label: 'Кросс-юзер дубликаты', value: (d) => d?.duplicate_stats?.cross_user_duplicates || 0, highlight: (d) => d?.duplicate_stats?.cross_user_duplicates > 5 },
            { label: 'Энтропия текста', value: (d) => d?.avg_text_entropy || 0, highlight: (d) => d?.avg_text_entropy < 2 },
            { label: 'Активных чаттеров', value: (d) => d?.active_chatters || 0 },
            { label: 'Зрителей', value: (d) => d?.viewer_count || 0 },
            { label: 'Молчащих', value: (d) => `${d?.chat_silent_ratio?.silent_pct || 0}%`, highlight: (d) => d?.chat_silent_ratio?.suspicious },
          ]}
        />

        {/* Category 4: Account Quality */}
        <CategoryCard
          icon={UserCheck}
          title="4. Качество аккаунтов"
          color="#ff6600"
          data={cats.account_quality}
          items={[
            { label: 'Всего пользователей', value: (d) => d?.total_users || 0 },
            { label: 'Ботов', value: (d) => d?.bot_count || 0, highlight: (d) => d?.bot_count > 0 },
            { label: 'Доля ботов', value: (d) => `${d?.bot_pct || 0}%`, highlight: (d) => d?.bot_pct > 30 },
            { label: 'Средний бот-скор', value: (d) => d?.avg_bot_score || 0 },
          ]}
        />

        {/* Category 5: Interaction */}
        <CategoryCard
          icon={Monitor}
          title="5. Взаимодействие (прокси)"
          color="#00cc44"
          data={cats.interaction}
          items={[
            { label: 'С цветом ника', value: (d) => `${d?.has_color || 0} (${d?.has_color_pct || 0}%)` },
            { label: 'Подписчиков', value: (d) => d?.subscribers || 0 },
            { label: 'Модераторов', value: (d) => d?.moderators || 0 },
            { label: 'Среднее бейджей', value: (d) => d?.avg_badges || 0 },
          ]}
        />
      </div>

      {/* Viewer Spikes Detail */}
      {cats.time_patterns?.viewer_spikes?.length > 0 && (
        <div className="glass mb-4" style={{ padding: 20 }}>
          <h2 style={{ fontSize: 18, fontWeight: 700, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
            <TrendingUp size={20} style={{ color: '#ffaa00' }} /> Аномальные скачки онлайна
          </h2>
          <table className="table">
            <thead>
              <tr>
                <th>Время</th>
                <th>До</th>
                <th>После</th>
                <th>Рост</th>
              </tr>
            </thead>
            <tbody>
              {cats.time_patterns.viewer_spikes.map((spike, i) => (
                <tr key={i}>
                  <td className="text-sm">{spike.timestamp ? formatDateTime(spike.timestamp) : '—'}</td>
                  <td>{formatCount(spike.before)}</td>
                  <td style={{ fontWeight: 700, color: 'var(--purple)' }}>{formatCount(spike.after)}</td>
                  <td style={{ color: '#ff6600', fontWeight: 700 }}>+{(spike.growth_rate * 100).toFixed(0)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function CategoryCard({ icon: Icon, title, color, data, items }) {
  return (
    <div className="glass" style={{ padding: 20, borderLeft: `4px solid ${color}` }}>
      <h2 style={{ fontSize: 16, fontWeight: 700, marginBottom: 12, display: 'flex', alignItems: 'center', gap: 8 }}>
        <Icon size={18} style={{ color }} /> {title}
      </h2>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
        {items.map((item, i) => {
          const val = item.value(data)
          const isHighlight = item.highlight ? item.highlight(data) : false
          return (
            <div key={i} style={{
              display: 'flex', justifyContent: 'space-between', alignItems: 'center',
              padding: '6px 0', borderBottom: '1px solid var(--glass-border)',
            }}>
              <span style={{ fontSize: 13, color: 'var(--text-dim)' }}>{item.label}</span>
              <span style={{
                fontSize: 14, fontWeight: 700,
                color: isHighlight ? '#ff6600' : 'var(--text)',
              }}>
                {val}
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
}
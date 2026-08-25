import { Fragment, useMemo } from 'react'
import {
  LineChart, Line, AreaChart, Area, BarChart, Bar,
  PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, Legend, ReferenceLine,
} from 'recharts'

const COLORS = ['#9146ff', '#00c7b0', '#ffa500', '#eb0400', '#a970ff', '#00b5ad', '#ff6b6b', '#4ecdc4']

const tooltipStyle = {
  background: 'var(--surface-solid)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  fontSize: 12,
  color: 'var(--text)',
}

const axisStyle = { fontSize: 11, fill: 'var(--text-muted)' }

// Unique id counter so multiple charts never share SVG gradient ids
let chartUid = 0

/** Server timestamps are naive UTC — mark them before formatting. */
function parseUtcTs(iso) {
  const s = String(iso)
  return new Date(/[zZ$]|[+-]\d{2}:?\d{2}$/.test(s) ? s : `${s}Z`)
}

function rowsSpanHours(data) {
  if (!data || data.length < 2) return 1
  const first = parseUtcTs(data[0].timestamp).getTime()
  const last = parseUtcTs(data[data.length - 1].timestamp).getTime()
  if (isNaN(first) || isNaN(last)) return 1
  return Math.abs(last - first) / 3600000
}

export function OnlineChart({ data, height = 250 }) {
  const uid = useMemo(() => ++chartUid, [])
  const { chartData, avg, longRange } = useMemo(() => {
    const rows = (data || []).map((d) => {
      const date = parseUtcTs(d.timestamp)
      return { date, viewers: d.viewers }
    })
    const longRange = rowsSpanHours(data) > 48
    const chartData = rows.map((r) => ({
      time: longRange
        ? r.date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })
        : r.date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }),
      viewers: r.viewers,
    }))
    const values = rows.map((r) => r.viewers).filter((v) => v > 0)
    const avg = values.length
      ? Math.round(values.reduce((a, b) => a + b, 0) / values.length)
      : 0
    return { chartData, avg, longRange }
  }, [data])

  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={chartData} margin={{ top: 10, right: 10, bottom: 0, left: -20 }}>
        <defs>
          <linearGradient id={`colorViewers-${uid}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#9146ff" stopOpacity={0.4} />
            <stop offset="95%" stopColor="#9146ff" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="time" tick={axisStyle} interval="preserveStartEnd" />
        <YAxis tick={axisStyle} />
        <Tooltip contentStyle={tooltipStyle} formatter={(v) => [Number(v).toLocaleString('ru-RU'), 'Зрителей']} />
        {avg > 0 && (
          <ReferenceLine
            y={avg}
            stroke="var(--text-muted)"
            strokeDasharray="6 4"
            label={{
              value: `среднее ${avg.toLocaleString('ru-RU')}`,
              fontSize: 11,
              fill: 'var(--text-muted)',
              position: 'insideTopRight',
            }}
          />
        )}
        <Area type="monotone" dataKey="viewers" stroke="#9146ff" strokeWidth={2} fill={`url(#colorViewers-${uid})`} />
      </AreaChart>
    </ResponsiveContainer>
  )
}

export function CompareChart({ series, streamers, height = 300 }) {
  // Merge all series by timestamp
  const allTs = new Set()
  Object.values(series || {}).forEach((arr) => arr.forEach((p) => allTs.add(p.timestamp)))
  const sortedTs = [...allTs].sort()
  const chartData = sortedTs.map((ts) => {
    const row = {
      time: parseUtcTs(ts).toLocaleString('ru-RU', {
        day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
      }),
    }
    for (const [sid, arr] of Object.entries(series || {})) {
      const point = arr.find((p) => p.timestamp === ts)
      const s = streamers?.find((st) => String(st.id) === sid)
      if (s) row[s.login] = point ? point.viewers : null
    }
    return row
  })
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={chartData} margin={{ top: 10, right: 10, bottom: 0, left: -20 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="time" tick={axisStyle} interval="preserveStartEnd" />
        <YAxis tick={axisStyle} />
        <Tooltip contentStyle={tooltipStyle} />
        <Legend />
        {streamers?.map((s, i) => (
          <Line
            key={s.id}
            type="monotone"
            dataKey={s.login}
            stroke={COLORS[i % COLORS.length]}
            strokeWidth={2}
            dot={false}
            connectNulls
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  )
}

export function BarChartCard({ data, dataKey = 'count', nameKey = 'name', height = 250, color }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data || []} margin={{ top: 10, right: 10, bottom: 0, left: -20 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey={nameKey} tick={axisStyle} interval={0} angle={-20} textAnchor="end" height={60} />
        <YAxis tick={axisStyle} />
        <Tooltip contentStyle={tooltipStyle} />
        <Bar dataKey={dataKey} radius={[4, 4, 0, 0]}>
          {(data || []).map((_, i) => (
            <Cell key={i} fill={color || COLORS[i % COLORS.length]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

export function PieChartCard({ data, dataKey = 'count', nameKey = 'game', height = 250 }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Pie
          data={data || []}
          dataKey={dataKey}
          nameKey={nameKey}
          cx="50%"
          cy="50%"
          outerRadius={80}
          label={({ name, percent }) => `${name} ${(percent * 100).toFixed(0)}%`}
          labelLine={false}
        >
          {(data || []).map((_, i) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Pie>
        <Tooltip contentStyle={tooltipStyle} />
      </PieChart>
    </ResponsiveContainer>
  )
}

/** Messages-per-minute timeline used by the chat activity panel. */
export function ChatTimelineChart({ data, height = 200 }) {
  const chartData = (data || []).map((p) => ({
    time: parseUtcTs(p.timestamp).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }),
    messages: p.count,
  }))
  if (chartData.length === 0) return null
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={chartData} margin={{ top: 10, right: 10, bottom: 0, left: -20 }}>
        <defs>
          <linearGradient id={`chatGrad-${++chartUid}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#00c7b0" stopOpacity={0.4} />
            <stop offset="95%" stopColor="#00c7b0" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
        <XAxis dataKey="time" tick={axisStyle} interval="preserveStartEnd" />
        <YAxis tick={axisStyle} allowDecimals={false} />
        <Tooltip contentStyle={tooltipStyle} formatter={(v) => [v, 'Сообщений']} />
        <Area type="monotone" dataKey="messages" stroke="#00c7b0" strokeWidth={2} fill={`url(#chatGrad-${chartUid})`} />
      </AreaChart>
    </ResponsiveContainer>
  )
}

export function Heatmap({ cells, height = 200 }) {
  const days = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']
  const hours = Array.from({ length: 24 }, (_, i) => i)
  const cellMap = {}
  ;(cells || []).forEach((c) => {
    cellMap[`${c.day_of_week}-${c.hour}`] = c.count
  })
  const maxCount = Math.max(1, ...Object.values(cellMap))

  function getColor(count) {
    if (!count) return 'var(--bg-3)'
    const intensity = count / maxCount
    const alpha = 0.15 + intensity * 0.85
    return `rgba(145, 70, 255, ${alpha})`
  }

  return (
    <div style={{ overflowX: 'auto' }}>
      <div className="heatmap-grid" style={{ minWidth: 600 }}>
        <div className="heatmap-label"></div>
        {hours.map((h) => (
          <div key={h} className="heatmap-label">{h}</div>
        ))}
        {days.map((day, dow) => (
          <Fragment key={day}>
            <div className="heatmap-label">{day}</div>
            {hours.map((h) => {
              const count = cellMap[`${dow}-${h}`] || 0
              return (
                <div
                  key={`${dow}-${h}`}
                  className="heatmap-cell"
                  style={{ background: getColor(count) }}
                  title={`${day} ${h}:00 — ${count} сообщений`}
                />
              )
            })}
          </Fragment>
        ))}
      </div>
    </div>
  )
}
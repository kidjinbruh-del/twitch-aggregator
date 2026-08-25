import { useState, useEffect, useCallback } from 'react'
import {
  BarChart3, PieChart as PieIcon, Smile, Terminal, Calendar, Download, GitCompare,
} from 'lucide-react'
import { api } from '../api/client'
import { formatCount } from '../hooks/useUtils'
import {
  BarChartCard, PieChartCard, Heatmap, CompareChart,
} from '../components/Charts'
import { LineSkeleton } from '../components/Skeleton'
import { useAutoRefresh } from '../hooks/useAutoRefresh'

export default function Analytics() {
  const [streamers, setStreamers] = useState([])
  const [categories, setCategories] = useState(null)
  const [emotes, setEmotes] = useState(null)
  const [commands, setCommands] = useState(null)
  const [heatmap, setHeatmap] = useState(null)
  const [compareIds, setCompareIds] = useState([])
  const [compareData, setCompareData] = useState(null)
  const [comparePeriod, setComparePeriod] = useState('24h')
  const [emoteStreamer, setEmoteStreamer] = useState(null)
  const [cmdStreamer, setCmdStreamer] = useState(null)

  useEffect(() => {
    api.listStreamers().then(setStreamers).catch(() => {})
  }, [])

  const loadGlobal = useCallback(async () => {
    try {
      const [cat, em, cmd, hm] = await Promise.all([
        api.getCategories(),
        api.getEmotes(emoteStreamer),
        api.getCommands(cmdStreamer),
        api.getHeatmap(),
      ])
      setCategories(cat)
      setEmotes(em)
      setCommands(cmd)
      setHeatmap(hm)
    } catch (err) {
      console.error(err)
    }
  }, [emoteStreamer, cmdStreamer])

  useEffect(() => { loadGlobal() }, [loadGlobal])
  useAutoRefresh(loadGlobal, 10000)

  // Load comparison data
  useEffect(() => {
    if (compareIds.length < 1) return
    api.compare(compareIds.join(','), comparePeriod)
      .then(setCompareData)
      .catch(() => setCompareData(null))
  }, [compareIds, comparePeriod])

  function toggleCompare(id) {
    setCompareIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id)
      if (prev.length >= 3) return [...prev.slice(1), id]
      return [...prev, id]
    })
  }

  return (
    <div className="main-content">
      <h1 className="page-title">
        <BarChart3 size={28} /> Аналитика
      </h1>

      {/* Export buttons */}
      <div className="flex gap-2 mb-4" style={{ flexWrap: 'wrap' }}>
        <button className="btn btn-ghost btn-sm" onClick={() => api.exportStreamers('csv')}>
          <Download size={14} /> Экспорт стримеров (CSV)
        </button>
        <button className="btn btn-ghost btn-sm" onClick={() => api.exportStreamers('json')}>
          <Download size={14} /> Экспорт стримеров (JSON)
        </button>
      </div>

      {/* Comparison */}
      <div className="glass mb-4" style={{ padding: 20 }}>
        <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
          <GitCompare size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
          Сравнение стримеров
        </h2>
        <div className="flex gap-2 mb-4" style={{ flexWrap: 'wrap' }}>
          {streamers.map((s) => (
            <button
              key={s.id}
              className={`btn btn-sm ${compareIds.includes(s.id) ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => toggleCompare(s.id)}
            >
              {s.display_name}
            </button>
          ))}
        </div>
        {compareIds.length > 0 && (
          <div className="flex gap-2 mb-4">
            {['24h', '7d', '30d'].map((p) => (
              <button key={p} className={`btn btn-sm ${comparePeriod === p ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setComparePeriod(p)}>
                {p === '24h' ? '24 часа' : p === '7d' ? '7 дней' : '30 дней'}
              </button>
            ))}
          </div>
        )}
        {compareData && compareData.streamers?.length > 0 ? (
          <CompareChart series={compareData.series} streamers={compareData.streamers} height={300} />
        ) : compareIds.length > 0 ? (
          <LineSkeleton height={300} />
        ) : (
          <div className="empty-state">
            <GitCompare size={48} />
            <p>Выберите 1-3 стримеров для сравнения</p>
          </div>
        )}
      </div>

      <div className="grid grid-2 mb-4">
        {/* Categories */}
        <div className="glass" style={{ padding: 20 }}>
          <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
            <PieIcon size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
            Популярные категории
          </h2>
          {categories && categories.length > 0 ? (
            <PieChartCard data={categories} dataKey="count" nameKey="game" height={250} />
          ) : categories ? (
            <div className="empty-state"><PieIcon size={48} /><p>Нет данных</p></div>
          ) : <LineSkeleton height={250} />}
        </div>

        {/* Emotes */}
        <div className="glass" style={{ padding: 20 }}>
          <div className="flex items-center justify-between mb-4">
            <h2 style={{ fontSize: 18, fontWeight: 700 }}>
              <Smile size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
              Топ эмоций
            </h2>
            <select
              className="search-input"
              style={{ paddingLeft: 12, width: 'auto', minWidth: 150 }}
              value={emoteStreamer || ''}
              onChange={(e) => setEmoteStreamer(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">Все</option>
              {streamers.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
            </select>
          </div>
          {emotes && emotes.length > 0 ? (
            <BarChartCard data={emotes.map((e) => ({ name: e.emote_name, count: e.count }))} dataKey="count" nameKey="name" height={250} />
          ) : emotes ? (
            <div className="empty-state"><Smile size={48} /><p>Нет данных</p></div>
          ) : <LineSkeleton height={250} />}
        </div>
      </div>

      <div className="grid grid-2 mb-4">
        {/* Commands */}
        <div className="glass" style={{ padding: 20 }}>
          <div className="flex items-center justify-between mb-4">
            <h2 style={{ fontSize: 18, fontWeight: 700 }}>
              <Terminal size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
              Топ команд
            </h2>
            <select
              className="search-input"
              style={{ paddingLeft: 12, width: 'auto', minWidth: 150 }}
              value={cmdStreamer || ''}
              onChange={(e) => setCmdStreamer(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">Все</option>
              {streamers.map((s) => <option key={s.id} value={s.id}>{s.display_name}</option>)}
            </select>
          </div>
          {commands && commands.length > 0 ? (
            <BarChartCard data={commands.map((c) => ({ name: c.name, count: c.count }))} dataKey="count" nameKey="name" height={250} color="#00c7b0" />
          ) : commands ? (
            <div className="empty-state"><Terminal size={48} /><p>Нет данных</p></div>
          ) : <LineSkeleton height={250} />}
        </div>

        {/* Heatmap */}
        <div className="glass" style={{ padding: 20 }}>
          <h2 className="mb-4" style={{ fontSize: 18, fontWeight: 700 }}>
            <Calendar size={20} style={{ display: 'inline', marginRight: 8, verticalAlign: 'middle' }} />
            Активность (день × час)
          </h2>
          {heatmap ? <Heatmap cells={heatmap} /> : <LineSkeleton height={200} />}
        </div>
      </div>
    </div>
  )
}
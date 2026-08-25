import { useNavigate } from 'react-router-dom'
import { Users, Clock } from 'lucide-react'
import { formatCount, formatUptime } from '../hooks/useUtils'

export default function StreamerCard({ streamer }) {
  const navigate = useNavigate()
  const thumb = streamer.offline_image_url || streamer.profile_image_url || ''

  return (
    <div
      className="glass glass-hover streamer-card"
      onClick={() => navigate(`/streamer/${streamer.login}`)}
    >
      <div className="thumb">
        {streamer.is_live ? (
          <img
            src={`https://static-cdn.jtvnw.net/previews-ttv/live_user_${streamer.login}-480x270.jpg`}
            alt={streamer.display_name}
            onError={(e) => { e.target.src = streamer.offline_image_url || '' }}
          />
        ) : thumb ? (
          <img src={thumb} alt={streamer.display_name} />
        ) : null}
        <div className="thumb-overlay">
          {streamer.is_live ? (
            <>
              <span className="live-badge">LIVE</span>
              <span className="viewers" style={{ color: '#fff' }}>
                <Users size={14} /> {formatCount(streamer.current_viewers)}
              </span>
            </>
          ) : (
            <span style={{ fontSize: 12, color: '#fff', opacity: 0.8 }}>Офлайн</span>
          )}
        </div>
      </div>
      <div className="info">
        <div className="info-row">
          <img className="avatar" src={streamer.profile_image_url} alt="" onError={(e) => { e.target.style.visibility = 'hidden' }} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="name">{streamer.display_name}</div>
            <div className="game">{streamer.is_live ? (streamer.current_game_name || '—') : 'Офлайн'}</div>
          </div>
          {streamer.broadcaster_type === 'partner' && <span className="badge-partner">P</span>}
          {streamer.broadcaster_type === 'affiliate' && <span className="badge-affiliate">A</span>}
        </div>
        {streamer.is_live && streamer.current_started_at && (
          <div className="viewers mt-2" style={{ gap: 4 }}>
            <Clock size={12} /> {formatUptime(streamer.current_started_at)}
            {streamer.current_stream_title && (
              <span className="text-muted" style={{ marginLeft: 8, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {streamer.current_stream_title}
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
import { useState, useMemo } from 'react'
import { X, Minus, ExternalLink, ChevronUp, ChevronDown } from 'lucide-react'

/**
 * Floating mini-player (picture-in-picture style).
 * Small fixed window in bottom-right corner.
 * Does NOT go fullscreen. Does NOT overlap content.
 */
export default function Player({ channel, onClose }) {
  const [minimized, setMinimized] = useState(false)

  const parent = window.location.hostname || 'localhost'
  const src = useMemo(() => {
    if (!channel) return null
    const params = new URLSearchParams({
      channel: channel,
      parent: parent,
      autoplay: 'true',
      muted: 'false',
    })
    return `https://player.twitch.tv/?${params.toString()}`
  }, [channel, parent])

  if (!channel) return null

  return (
    <div style={{
      position: 'fixed',
      bottom: 16,
      right: 16,
      zIndex: 9999,
      width: minimized ? 240 : 400,
      borderRadius: 12,
      overflow: 'hidden',
      boxShadow: '0 8px 32px rgba(0,0,0,0.5)',
      background: 'var(--surface)',
      border: '1px solid var(--glass-border)',
      transition: 'width 0.2s ease',
    }}>
      {/* Title bar */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        gap: 6,
        padding: '6px 10px',
        background: 'var(--bg-elevated)',
        borderBottom: '1px solid var(--glass-border)',
        cursor: 'pointer',
      }}>
        <span style={{
          fontSize: 12,
          fontWeight: 700,
          color: 'var(--red)',
          flex: 1,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}>
          ● {channel}
        </span>
        <a
          href={`https://www.twitch.tv/${channel}`}
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: 'var(--text-dim)', display: 'flex' }}
          title="Открыть на Twitch"
        >
          <ExternalLink size={14} />
        </a>
        <button
          onClick={() => setMinimized(!minimized)}
          style={{ color: 'var(--text-dim)', background: 'none', border: 'none', cursor: 'pointer', display: 'flex' }}
          title={minimized ? 'Развернуть' : 'Свернуть'}
        >
          {minimized ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>
        <button
          onClick={onClose}
          style={{ color: 'var(--text-dim)', background: 'none', border: 'none', cursor: 'pointer', display: 'flex' }}
          title="Закрыть"
        >
          <X size={14} />
        </button>
      </div>

      {/* Player iframe */}
      {!minimized && (
        <div style={{ position: 'relative', width: '100%', aspectRatio: '16/9' }}>
          <iframe
            src={src}
            title={`Twitch player - ${channel}`}
            style={{
              width: '100%',
              height: '100%',
              border: 'none',
              display: 'block',
            }}
            allow="autoplay; fullscreen"
            // Do NOT use allowFullScreen — prevents going fullscreen
          />
        </div>
      )}
    </div>
  )
}
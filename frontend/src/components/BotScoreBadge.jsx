import { Bot, UserCheck, AlertTriangle, ShieldAlert, ShieldCheck } from 'lucide-react'

export function getBotLabel(score) {
  if (score >= 75) return { label: 'Бот', color: '#ff0033', icon: Bot }
  if (score >= 50) return { label: 'Вероятный бот', color: '#ff6600', icon: ShieldAlert }
  if (score >= 30) return { label: 'Подозрительный', color: '#ffaa00', icon: AlertTriangle }
  if (score >= 15) return { label: 'Возможно бот', color: '#ffdd00', icon: AlertTriangle }
  return { label: 'Человек', color: '#00cc44', icon: ShieldCheck }
}

export function getBotColor(score) {
  if (score >= 75) return '#ff0033'
  if (score >= 50) return '#ff6600'
  if (score >= 30) return '#ffaa00'
  if (score >= 15) return '#ffdd00'
  return '#00cc44'
}

export default function BotScoreBadge({ score, size = 'sm' }) {
  const { label, color, icon: Icon } = getBotLabel(score)
  const sizes = {
    sm: { badge: 'bot-badge-sm', icon: 12, text: 11 },
    md: { badge: 'bot-badge-md', icon: 14, text: 13 },
    lg: { badge: 'bot-badge-lg', icon: 18, text: 16 },
  }
  const s = sizes[size] || sizes.sm

  return (
    <span
      className={`bot-badge ${s.badge}`}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 4,
        padding: size === 'lg' ? '4px 12px' : '2px 8px',
        borderRadius: 12,
        background: `${color}22`,
        border: `1px solid ${color}66`,
        color: color,
        fontWeight: 700,
        fontSize: s.text,
        whiteSpace: 'nowrap',
      }}
    >
      <Icon size={s.icon} />
      {label} ({score})
    </span>
  )
}
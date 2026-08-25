import { NavLink } from 'react-router-dom'
import { Sun, Moon, Radio, BarChart3, MessageSquare, LayoutDashboard, Settings, Bot, Network, Users, Sparkles } from 'lucide-react'
import SearchBar from './SearchBar'

export default function Header({ theme, onToggleTheme }) {
  const navItems = [
    { to: '/', label: 'Дашборд', icon: LayoutDashboard },
    { to: '/analytics', label: 'Аналитика', icon: BarChart3 },
    { to: '/agents', label: 'Агенты', icon: Sparkles },
    { to: '/audience', label: 'Аудитории', icon: Network },
    { to: '/viewers', label: 'Зрители', icon: Users },
    { to: '/chat', label: 'Чат архив', icon: MessageSquare },
    { to: '/bots', label: 'Боты', icon: Bot },
    { to: '/manage', label: 'Управление', icon: Settings },
  ]

  return (
    <header className="header">
      <NavLink to="/" className="header-logo">
        <Radio size={24} />
        <span>TwitchAgg</span>
      </NavLink>
      <SearchBar />
      <nav className="header-nav">
        {navItems.map((item) => {
          const Icon = item.icon
          return (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => isActive ? 'active' : ''}
              end={item.to === '/'}
            >
              <Icon size={16} style={{ display: 'inline', marginRight: 4, verticalAlign: 'middle' }} />
              {item.label}
            </NavLink>
          )
        })}
      </nav>
      <button
        className="btn btn-icon btn-ghost"
        onClick={onToggleTheme}
        title={theme === 'dark' ? 'Светлая тема' : 'Тёмная тема'}
      >
        {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
      </button>
    </header>
  )
}
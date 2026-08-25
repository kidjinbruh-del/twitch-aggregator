import { useState, useCallback, lazy, Suspense } from 'react'
import { Routes, Route } from 'react-router-dom'
import Header from './components/Header'
import Player from './components/Player'
import { LineSkeleton } from './components/Skeleton'
import { useTheme } from './hooks/useUtils'

// Code-split every page: the initial bundle stays small and each route
// loads on demand.
const Dashboard = lazy(() => import('./pages/Dashboard'))
const StreamerPage = lazy(() => import('./pages/StreamerPage'))
const ChatArchive = lazy(() => import('./pages/ChatArchive'))
const Analytics = lazy(() => import('./pages/Analytics'))
const Manage = lazy(() => import('./pages/Manage'))
const BotAnalysis = lazy(() => import('./pages/BotAnalysis'))
const UserPage = lazy(() => import('./pages/UserPage'))
const BotReport = lazy(() => import('./pages/BotReport'))
const Audience = lazy(() => import('./pages/Audience'))
const Viewers = lazy(() => import('./pages/Viewers'))
const Agents = lazy(() => import('./pages/Agents'))

function PageFallback() {
  return (
    <div className="main-content">
      <LineSkeleton height={400} />
    </div>
  )
}

export default function App() {
  const { theme, toggleTheme } = useTheme()
  const [playerChannel, setPlayerChannel] = useState(null)

  // The player lives OUTSIDE <Routes> so navigating never remounts it.
  const handlePlay = useCallback((login) => {
    setPlayerChannel(login)
  }, [])

  const handleClosePlayer = useCallback(() => {
    setPlayerChannel(null)
  }, [])

  return (
    <div className="app-layout">
      <Header theme={theme} onToggleTheme={toggleTheme} />

      {/* Floating mini-player — PiP style */}
      <Player channel={playerChannel} onClose={handleClosePlayer} />

      <Suspense fallback={<PageFallback />}>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/streamer/:login" element={<StreamerPage onPlay={handlePlay} />} />
          <Route path="/chat" element={<ChatArchive />} />
          <Route path="/analytics" element={<Analytics />} />
          <Route path="/manage" element={<Manage />} />
          <Route path="/bots" element={<BotAnalysis />} />
          <Route path="/audience" element={<Audience />} />
          <Route path="/viewers" element={<Viewers />} />
          <Route path="/agents" element={<Agents />} />
          <Route path="/user/:userId" element={<UserPage />} />
          <Route path="/bot-report/:streamerId" element={<BotReport />} />
        </Routes>
      </Suspense>
    </div>
  )
}

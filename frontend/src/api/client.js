const BASE = '/api'

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...options.headers },
    ...options,
  })
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try {
      const body = await res.json()
      msg = body.detail || msg
    } catch { /* ignore */ }
    throw new Error(msg)
  }
  if (res.status === 204) return null
  return res.json()
}

export const api = {
  // Streamers
  listStreamers: () => request('/streamers'),
  getStreamer: (id) => request(`/streamers/${id}`),
  addStreamer: (login) => request('/streamers', { method: 'POST', body: JSON.stringify({ login }) }),
  updateStreamer: (id, data) => request(`/streamers/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deleteStreamer: (id) => request(`/streamers/${id}`, { method: 'DELETE' }),
  pollStreamer: (id) => request(`/streamers/${id}/poll`, { method: 'POST' }),

  // Search
  search: (q) => request(`/search?q=${encodeURIComponent(q)}`),

  // Sessions & snapshots
  getSessions: (id, limit = 50) => request(`/streamers/${id}/sessions?limit=${limit}`),
  getOnlineHistory: (id, period = '24h') => request(`/streamers/${id}/online?period=${period}`),
  getStreamerStats: (id, period = '30d') => request(`/streamers/${id}/stats?period=${period}`),

  // Chat
  getChat: (id, params = {}) => {
    const qs = new URLSearchParams({ limit: params.limit || 100, ...params }).toString()
    return request(`/streamers/${id}/chat?${qs}`)
  },
  getEvents: (id, limit = 100) => request(`/streamers/${id}/events?limit=${limit}`),
  searchChat: (q, params = {}) => {
    const qs = new URLSearchParams({ q, ...params }).toString()
    return request(`/chat/search?${qs}`)
  },
  getUserStats: (id, limit = 20) => request(`/streamers/${id}/user-stats?limit=${limit}`),
  getChatStats: (id, hours = 3) => request(`/streamers/${id}/chat-stats?hours=${hours}`),

  // Users & Bots
  listUsers: (botOnly = false, limit = 100) => request(`/users?bot_only=${botOnly}&limit=${limit}`),
  getUser: (userId) => request(`/users/${userId}`),
  getUserMessages: (userId, limit = 100) => request(`/users/${userId}/messages?limit=${limit}`),
  getStreamerUsers: (id, botOnly = false) => request(`/streamers/${id}/users?bot_only=${botOnly}`),
  getStreamerBots: (id) => request(`/streamers/${id}/bots`),
  getBotReport: (id) => request(`/streamers/${id}/bot-report`),
  getBotDetectionReport: (id) => request(`/streamers/${id}/bot-detection-report`),
  getBotAnalytics: () => request('/analytics/bots'),
  getBotDashboard: () => request('/analytics/bot-dashboard'),

  // Analytics
  getOverview: () => request('/analytics/overview'),
  getCategories: () => request('/analytics/categories'),
  getEmotes: (streamerId) => request(`/analytics/emotes${streamerId ? `?streamer_id=${streamerId}` : ''}`),
  getCommands: (streamerId) => request(`/analytics/commands${streamerId ? `?streamer_id=${streamerId}` : ''}`),
  getHeatmap: (streamerId) => request(`/analytics/heatmap${streamerId ? `?streamer_id=${streamerId}` : ''}`),
  compare: (ids, period = '24h') => request(`/analytics/compare?ids=${ids}&period=${period}`),
  getTopStreams: () => request('/analytics/top-streams'),

  // Audience adjacency
  getAudienceOverlap: (days = 7) => request(`/analytics/audience-overlap?days=${days}`),
  getAudienceDetail: (id, days = 7) => request(`/streamers/${id}/audience-detail?days=${days}&top=30`),
  getTravelers: (days = 7, minChannels = 3) => request(`/analytics/travelers?days=${days}&min_channels=${minChannels}`),
  getCoPresence: (minutes = 10) => request(`/analytics/co-presence?minutes=${minutes}`),
  getPresenceStats: () => request('/analytics/presence-stats'),
  getPresenceOverlap: (days = 7) => request(`/analytics/presence-overlap?days=${days}`),
  getSilentTravelers: (days = 7, minChannels = 3) => request(`/analytics/silent-travelers?days=${days}&min_channels=${minChannels}`),
  getViewerAnomalies: (id, hours = 24) => request(`/streamers/${id}/viewer-anomalies?hours=${hours}`),
  getViewers: (params = {}) => {
    const qs = new URLSearchParams(params).toString()
    return request(`/viewers?${qs}`)
  },
  enrichUsers: (limit = 20) => request(`/users/enrich?limit=${limit}`, { method: 'POST' }),
  getAgentsStatus: () => request('/agents/status'),
  getFarms: (days = 30, minSize = 4) => request(`/agents/farms?days=${days}&min_size=${minSize}`),
  investigate: (id, hours = 24, days = 7) => request(`/streamers/${id}/investigation?hours=${hours}&days=${days}`),

  // Zonian external logs
  importZonian: (id, limit = 2000) => request(`/streamers/${id}/import-zonian?limit=${limit}`, { method: 'POST' }),
  getNameHistory: (userId) => request(`/users/${userId}/name-history`),

  // Export
  exportStreamers: (fmt = 'csv') => window.open(`${BASE}/export/streamers?fmt=${fmt}`, '_blank'),
  exportSessions: (id, fmt = 'csv') => window.open(`${BASE}/export/streamers/${id}/sessions?fmt=${fmt}`, '_blank'),
  exportChat: (id, fmt = 'csv') => window.open(`${BASE}/export/streamers/${id}/chat?fmt=${fmt}`, '_blank'),
  exportObsidian: () => window.open(`${BASE}/export/obsidian`, '_blank'),
  exportObsidianStreamer: (id) => window.open(`${BASE}/export/obsidian/${id}`, '_blank'),
}
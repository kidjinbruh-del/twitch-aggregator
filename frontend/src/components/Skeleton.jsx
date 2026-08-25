export function CardSkeleton() {
  return (
    <div className="glass" style={{ overflow: 'hidden' }}>
      <div className="skeleton" style={{ aspectRatio: '16/9' }} />
      <div style={{ padding: 14 }}>
        <div className="flex items-center gap-3">
          <div className="skeleton" style={{ width: 40, height: 40, borderRadius: '50%' }} />
          <div style={{ flex: 1 }}>
            <div className="skeleton" style={{ height: 16, width: '60%', marginBottom: 6 }} />
            <div className="skeleton" style={{ height: 12, width: '40%' }} />
          </div>
        </div>
      </div>
    </div>
  )
}

export function CardGridSkeleton({ count = 6 }) {
  return (
    <div className="grid grid-cards">
      {Array.from({ length: count }).map((_, i) => (
        <CardSkeleton key={i} />
      ))}
    </div>
  )
}

export function LineSkeleton({ height = 200 }) {
  return <div className="skeleton" style={{ height, borderRadius: 'var(--radius)' }} />
}

export function TableSkeleton({ rows = 5 }) {
  return (
    <div>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton" style={{ height: 48, marginBottom: 8, borderRadius: 4 }} />
      ))}
    </div>
  )
}
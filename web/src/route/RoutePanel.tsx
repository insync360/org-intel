import { useState } from 'react'
import type { RouteModel } from './routeFromEvents'
import { LABEL_X, layoutRoute, type PlacedStop } from './routeLayout'

const WIDTH = 340

/** "How this was answered": the route of one answer, drawn from its live trace. Calm: no animation. */
export function RoutePanel({ model, question }: { model: RouteModel | null; question: string | null }) {
  const [showSql, setShowSql] = useState(false)
  if (!model || !question) {
    return (
      <aside className="route" aria-label="How this was answered">
        <h2>How this was answered</h2>
        <p className="muted small">Waiting for a question</p>
        <p className="muted">Each answer draws its route here: how the question was read, which line it took to the
          documents, and why it answered or declined.</p>
      </aside>
    )
  }
  const layout = layoutRoute(model)
  return (
    <aside className="route" aria-label="How this was answered">
      <h2>How this was answered</h2>
      <p className="muted small">For: {question}</p>
      <div className="route-map" style={{ width: WIDTH, height: layout.height }} data-testid="route-map">
        <svg aria-hidden="true" width={WIDTH} height={layout.height} viewBox={`0 0 ${WIDTH} ${layout.height}`}>
          <defs>
            <filter id="lglow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="3" /></filter>
          </defs>
          {layout.paths.map((p, i) =>
            p.tone === 'not-needed' ? (
              <path key={i} d={p.d} className="route-not-needed" data-tone={p.tone} />
            ) : p.tone === 'fallback' ? (
              <path key={i} d={p.d} className="route-fallback" data-tone={p.tone} />
            ) : (
              <g key={i}>
                <path d={p.d} className="route-glow" filter="url(#lglow)" />
                <path d={p.d} className="route-taken" data-tone={p.tone} />
              </g>
            ))}
        </svg>
        {layout.ghosts.map((g) => (
          <div key={g.label}>
            <span className="dot ghost" style={{ left: g.x - 5, top: g.y - 5 }} />
            <span className="route-ghost" style={{ left: LABEL_X, top: g.y - 9 }}>{g.label} <small>not needed</small></span>
          </div>
        ))}
        {layout.stops.map((s) => <StopMark key={s.key} stop={s} />)}
      </div>
      {model.sql && (
        <>
          <button type="button" className="btn-quiet" onClick={() => setShowSql(!showSql)} aria-expanded={showSql}>
            {showSql ? 'Hide the query' : 'Show the query'}
          </button>
          {showSql && <pre className="sql">{model.sql}</pre>}
        </>
      )}
      <div className="route-key">
        <span><i className="lime" />Route taken</span>
        <span><i className="grey" />Not needed</span>
        {model.fellBack && <span><i className="magenta" />Fallback</span>}
      </div>
    </aside>
  )
}

function StopMark({ stop }: { stop: PlacedStop }) {
  const size = stop.kind === 'end' ? 18 : 12
  const cls = ['dot', stop.kind, stop.tone].join(' ')
  return (
    <>
      <span className={cls} style={{ left: stop.x - size / 2, top: stop.y - size / 2, width: size, height: size }} />
      <div className={`route-label ${stop.tone}`} style={{ left: LABEL_X, top: stop.y - 10 }}>
        {stop.label}
        {stop.sub && <span>{stop.sub}</span>}
      </div>
    </>
  )
}

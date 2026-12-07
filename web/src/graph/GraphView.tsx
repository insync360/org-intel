import { useMemo, useState, type KeyboardEvent } from 'react'
import {
  COLUMNS, describe, focusSet, LINK_COLORS, LINK_NAMES, pathColumns, shortLabel, subLabel, TYPE_NAMES,
  type Graph, type GraphNode, type LinkType, type NodeType,
} from './graphModel'
import { arc, layoutNetwork } from './networkLayout'

const W = 1100
const H = 560

/** The knowledge graph: a Network view (who links to whom) and a Path view (read left to right). Click to focus. */
export function GraphView({ graph }: { graph: Graph }) {
  const [view, setView] = useState<'network' | 'path'>('network')
  const [focus, setFocus] = useState<string | null>(null)
  const focused = useMemo(() => (focus ? focusSet(graph, focus) : null), [graph, focus])
  const toggle = (id: string) => setFocus((f) => (f === id ? null : id))
  const focusNode = graph.nodes.find((n) => n.id === focus)

  return (
    <div className="graph">
      <div className="graph-bar">
        <div className="legend">
          {COLUMNS.map((t) => <span key={t}><Shape type={t} size={12} x={6} y={6} solo />{TYPE_NAMES[t][0]}</span>)}
          <span className="muted">
            {view === 'network' ? 'Size shows how many links an entity has. ' : 'Read left to right. '}
            {focusNode ? `Focused on ${shortLabel(focusNode)}: click it again to see everything.` : 'Click an entity to follow its path.'}
          </span>
        </div>
        <div className="segmented" role="group" aria-label="Graph view">
          <button type="button" aria-pressed={view === 'network'} onClick={() => setView('network')}>Network</button>
          <button type="button" aria-pressed={view === 'path'} onClick={() => setView('path')}>Path</button>
        </div>
      </div>
      <div className="legend">
        <span className="muted">Links:</span>
        {(Object.keys(LINK_NAMES) as LinkType[]).map((t) => (
          <span key={t}><i className="link-key" style={{ background: LINK_COLORS[t] }} />{LINK_NAMES[t]}</span>
        ))}
      </div>
      <div className="graph-box">
        {view === 'network'
          ? <Network graph={graph} focused={focused} onPick={toggle} />
          : <PathView graph={graph} focused={focused} onPick={toggle} />}
      </div>
      <div className="graph-info">
        <div aria-live="polite">
          {focusNode ? (
            <><h3>{focusNode.label}</h3><p>{describe(graph, focusNode.id)}</p></>
          ) : (
            <><h3>Nothing selected</h3><p className="muted">Click a machine, part, component, supplier or contract to light up
              everything linked to it: the chain of facts a question about it would follow.</p></>
          )}
        </div>
        <div>
          <h3>{graph.counts.nodes} entities, {graph.counts.links} links</h3>
          <p className="muted">Extracted against a fixed schema, duplicates merged, every entity linked to its source
            documents. Built from the fact tables ({graph.built_from === 'postgres' ? 'Postgres' : graph.built_from}); Neo4j next.</p>
        </div>
      </div>
    </div>
  )
}

type ViewProps = { graph: Graph; focused: { nodes: Set<string>; links: Set<number> } | null; onPick: (id: string) => void }

function Network({ graph, focused, onPick }: ViewProps) {
  const layout = useMemo(() => layoutNetwork(graph, W, H), [graph])
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="graph-svg" role="img" aria-label="Knowledge graph, network view">
      <Glow />
      {graph.links.map((l, i) => {
        const a = layout.byId.get(l.source)
        const b = layout.byId.get(l.target)
        if (!a || !b) return null
        const on = !focused || focused.links.has(i)
        return (
          <path key={i} d={arc(a, b)} fill="none" stroke={LINK_COLORS[l.type]} strokeWidth={focused && on ? 3 : 1.6}
            opacity={on ? (focused ? 1 : 0.55) : 0.08} filter={focused && on ? 'url(#gglow)' : undefined} />
        )
      })}
      {layout.nodes.map((n) => (
        <NodeMark key={n.id} node={n} x={n.x} y={n.y} size={n.r * 2} state={state(n.id, focused)} onPick={onPick}
          label={shortLabel(n)} />
      ))}
    </svg>
  )
}

function PathView({ graph, focused, onPick }: ViewProps) {
  const columns = useMemo(() => pathColumns(graph), [graph])
  const rows = Math.max(...columns.map((c) => c.length))
  const width = 1260
  const colW = width / COLUMNS.length
  const rowH = 86
  const height = 70 + rows * rowH
  const pos = new Map<string, { x: number; y: number }>()
  columns.forEach((col, c) => col.forEach((n, r) => pos.set(n.id, { x: colW / 2 + c * colW, y: 70 + r * rowH + (rows - col.length) * rowH / 2 })))
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="graph-svg" role="img" aria-label="Knowledge graph, path view">
      <Glow />
      {COLUMNS.map((t, c) => (
        <text key={t} x={colW / 2 + c * colW} y={30} textAnchor="middle" className="col-head">{TYPE_NAMES[t][1]}</text>
      ))}
      {graph.links.map((l, i) => {
        const a = pos.get(l.source)
        const b = pos.get(l.target)
        if (!a || !b) return null
        const on = !focused || focused.links.has(i)
        const x1 = a.x + 14
        const x2 = b.x - 14
        const mid = (x1 + x2) / 2
        return (
          <path key={i} d={`M${x1} ${a.y} C${mid} ${a.y} ${mid} ${b.y} ${x2} ${b.y}`} fill="none" stroke={LINK_COLORS[l.type]}
            strokeWidth={focused && on ? 3 : 1.6} opacity={on ? (focused ? 1 : 0.6) : 0.08}
            filter={focused && on ? 'url(#gglow)' : undefined} />
        )
      })}
      {columns.flat().map((n) => {
        const p = pos.get(n.id) as { x: number; y: number }
        return (
          <NodeMark key={n.id} node={n} x={p.x} y={p.y} size={18} state={state(n.id, focused)} onPick={onPick}
            label={clip(shortLabel(n), 24)} sub={clip(subLabel(graph, n), 30)} />
        )
      })}
    </svg>
  )
}

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s)

type MarkState = 'normal' | 'on' | 'off'
const state = (id: string, focused: ViewProps['focused']): MarkState => (!focused ? 'normal' : focused.nodes.has(id) ? 'on' : 'off')

function NodeMark({ node, x, y, size, state, onPick, label, sub }: {
  node: GraphNode; x: number; y: number; size: number; state: MarkState; onPick: (id: string) => void
  label: string; sub?: string
}) {
  const key = (e: KeyboardEvent) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(node.id) } }
  return (
    <g role="button" tabIndex={0} aria-label={node.label} aria-pressed={state === 'on'} className={`node ${state}`}
      onClick={() => onPick(node.id)} onKeyDown={key}>
      <Shape type={node.type} size={size} x={x} y={y} lit={state === 'on'} />
      <text x={x} y={y + size / 2 + 15} textAnchor="middle" className="node-label">{label}</text>
      {sub && <text x={x} y={y + size / 2 + 29} textAnchor="middle" className="node-sub">{sub}</text>}
    </g>
  )
}

/** One shape per type: machine square, part sphere, component ring, supplier diamond, contract sheet. */
function Shape({ type, size, x, y, lit, solo }: { type: NodeType; size: number; x: number; y: number; lit?: boolean; solo?: boolean }) {
  const h = size / 2
  const shape = (() => {
    switch (type) {
      case 'machine': return <rect x={x - h * 0.8} y={y - h * 0.8} width={h * 1.6} height={h * 1.6} className="s-machine" />
      case 'part': return <circle cx={x} cy={y} r={h} className="s-part" />
      case 'component': return <circle cx={x} cy={y} r={h * 0.8} className="s-component" />
      case 'supplier': return <rect x={x - h * 0.7} y={y - h * 0.7} width={h * 1.4} height={h * 1.4} transform={`rotate(45 ${x} ${y})`} className="s-supplier" />
      case 'contract': return <rect x={x - h * 0.55} y={y - h * 0.75} width={h * 1.1} height={h * 1.5} className="s-contract" />
    }
  })()
  if (solo) return <svg width={size} height={size} className={`shape-key ${type}`} aria-hidden="true">{shape}</svg>
  return <g className={lit ? 'lit' : undefined}>{shape}</g>
}

function Glow() {
  return (
    <defs>
      {/* userSpaceOnUse: a horizontal line has a zero-height box, and a box-relative filter would hide it */}
      <filter id="gglow" filterUnits="userSpaceOnUse" x="-50" y="-50" width="2000" height="2000">
        <feGaussianBlur stdDeviation="2.5" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
      </filter>
      <radialGradient id="sphere" cx="35%" cy="35%" r="70%">
        <stop offset="0%" stopColor="#9A9A9A" /><stop offset="100%" stopColor="#3A3A3A" />
      </radialGradient>
      <radialGradient id="sphere-lit" cx="35%" cy="35%" r="70%">
        <stop offset="0%" stopColor="#FFFFFF" /><stop offset="100%" stopColor="#BDBDBD" />
      </radialGradient>
    </defs>
  )
}

import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type SimulationNodeDatum } from 'd3-force'
import { columnsOf, type Graph, type GraphNode } from './graphModel'

export type Placed = GraphNode & { x: number; y: number; r: number }
export type NetworkLayout = { nodes: Placed[]; byId: Map<string, Placed>; width: number; height: number }

type SimNode = SimulationNodeDatum & { id: string; r: number; column: number }

/** Bigger nodes have more links ("Size shows how many links an entity has"). */
export const radius = (links: number) => 7 + 4 * Math.sqrt(links)

/**
 * Where each node goes. The force simulation is run to rest here, once, from fixed start positions (one column per
 * type), so the picture is the same on every load and nothing moves on screen. Pure: tested without a browser.
 */
export function layoutNetwork(graph: Graph, width: number, height: number): NetworkLayout {
  const pad = 60
  const columns = columnsOf(graph)
  const colX = (c: number) => pad + ((width - 2 * pad) * c) / Math.max(1, columns.length - 1)
  const counts = new Map<number, number>()
  const sim: SimNode[] = graph.nodes.map((n) => {
    const column = columns.indexOf(n.type)
    const row = counts.get(column) ?? 0
    counts.set(column, row + 1)
    return { id: n.id, r: radius(n.links), column, x: colX(column), y: pad + row * 70 }
  })
  const links = graph.links.map((l) => ({ source: l.source, target: l.target }))
  forceSimulation(sim)
    .force('link', forceLink<SimNode, { source: string; target: string }>(links).id((d) => d.id).distance(95).strength(0.6))
    .force('charge', forceManyBody().strength(-320))
    .force('x', forceX<SimNode>((d) => colX(d.column)).strength(0.08))
    .force('y', forceY(height / 2).strength(0.06))
    .force('collide', forceCollide<SimNode>((d) => d.r + 26))
    .stop()
    .tick(320)

  // Fit the result into the box
  const xs = sim.map((d) => d.x ?? 0)
  const ys = sim.map((d) => d.y ?? 0)
  const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
  const scale = Math.min((width - 2 * pad) / Math.max(1, maxX - minX), (height - 2 * pad) / Math.max(1, maxY - minY), 1.6)
  const offX = (width - (maxX - minX) * scale) / 2
  const offY = (height - (maxY - minY) * scale) / 2
  const nodes: Placed[] = graph.nodes.map((n, i) => ({
    ...n,
    r: sim[i].r,
    x: Math.round(offX + ((sim[i].x ?? 0) - minX) * scale),
    y: Math.round(offY + ((sim[i].y ?? 0) - minY) * scale),
  }))
  return { nodes, byId: new Map(nodes.map((n) => [n.id, n])), width, height }
}

/** A gently curved line between two points (bowed to one side, so parallel links don't overlap). */
export function arc(a: { x: number; y: number }, b: { x: number; y: number }): string {
  const mx = (a.x + b.x) / 2
  const my = (a.y + b.y) / 2
  const dx = b.x - a.x
  const dy = b.y - a.y
  const cx = mx - dy * 0.12
  const cy = my + dx * 0.12
  return `M${a.x} ${a.y} Q${Math.round(cx)} ${Math.round(cy)} ${b.x} ${b.y}`
}

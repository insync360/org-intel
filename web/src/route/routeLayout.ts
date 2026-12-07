import type { Lane, RouteModel, Stop, Tone } from './routeFromEvents'

/**
 * Where everything in the route panel goes. Lanes are two vertical lines; a change of lane is a smooth S-curve
 * whose control points sit straight above and below its ends, so every stop has a vertical tangent (the design's
 * "C30 230 96 220 96 270" curves). Pure, so the geometry is unit-tested.
 */
export const LANE_X: Record<Lane, number> = { main: 30, side: 96 }
export const TOP = 20
export const STEP = 70
export const CURVE = 26 // extra room where the path changes lane

export type PlacedStop = Stop & { x: number; y: number }
export type PathPart = { d: string; tone: Tone | 'not-needed' }
export type Ghost = { label: string; x: number; y: number }
export type RouteLayout = { stops: PlacedStop[]; paths: PathPart[]; ghosts: Ghost[]; height: number }

export function layoutRoute(model: RouteModel): RouteLayout {
  const stops: PlacedStop[] = []
  let y = TOP
  model.stops.forEach((s, i) => {
    const prev = model.stops[i - 1]
    if (prev) y += STEP + (prev.lane !== s.lane ? CURVE : 0)
    stops.push({ ...s, x: LANE_X[s.lane], y })
  })

  const paths: PathPart[] = []
  // One path per run of the same colour, so the glow is continuous along it
  let run: { tone: Tone; d: string } | null = null
  const firstFallback = stops.findIndex((s) => s.tone === 'fallback')
  for (let i = 1; i < stops.length; i++) {
    const a = stops[i - 1]
    const b = stops[i]
    // Lime up to the fallback; magenta from the fallback on (the design's declined route)
    const segTone: Tone = firstFallback >= 0 && i >= firstFallback ? 'fallback' : 'taken'
    if (!run || run.tone !== segTone) {
      if (run) paths.push(run)
      run = { tone: segTone, d: `M${a.x} ${a.y}` }
    }
    run.d += ' ' + segment(a, b)
  }
  if (run) paths.push(run)

  const ghosts: Ghost[] = []
  const nn = model.notNeeded
  if (nn && stops[nn.from]) {
    const fork = stops[nn.from]
    const joinY = stops[nn.to]?.y ?? stops[stops.length - 1].y + STEP + CURVE
    const x = LANE_X[nn.lane]
    if (nn.lane === 'main') {
      paths.unshift({ tone: 'not-needed', d: `M${x} ${fork.y} V${joinY}` })
    } else {
      // A detour the question didn't take: out to the side lane and back, drawn as a grey hairline
      const out = fork.y + STEP
      const back = Math.max(out, joinY - STEP)
      paths.unshift({ tone: 'not-needed', d: `M${fork.x} ${fork.y} ${curve(fork.x, fork.y, x, out)} V${back} ${curve(x, back, fork.x, joinY)}` })
    }
    const top = nn.lane === 'main' ? fork.y : fork.y + STEP
    const bottom = nn.lane === 'main' ? joinY : Math.max(top, joinY - STEP)
    nn.labels.forEach((label, i) => {
      const gy = nn.lane === 'main' ? top + ((bottom - top) * (i + 1)) / (nn.labels.length + 1) : (top + bottom) / 2
      ghosts.push({ label, x, y: Math.round(gy) })
    })
  }

  const height = (stops.length ? stops[stops.length - 1].y : TOP) + 40
  return { stops, paths, ghosts, height }
}

function segment(a: { x: number; y: number }, b: { x: number; y: number }): string {
  return a.x === b.x ? `V${b.y}` : curve(a.x, a.y, b.x, b.y)
}

/** A cubic S-curve from (x1, y1) to (x2, y2): control points straight below the start and above the end. */
export function curve(x1: number, y1: number, x2: number, y2: number): string {
  const k = (y2 - y1) / 2
  return `C${x1} ${y1 + k} ${x2} ${y2 - k} ${x2} ${y2}`
}

import type { Lane, RouteModel, Stop, Tone } from './routeFromEvents'

/**
 * Where everything in the route panel goes. Lanes are two vertical lines; a change of lane is a smooth S-curve
 * whose control points sit straight above and below its ends, so every stop has a vertical tangent (the design's
 * "C30 230 96 220 96 270" curves). Pure, so the geometry is unit-tested.
 */
export const LANE_X: Record<Lane, number> = { main: 30, side: 96 }
/** M12: every label starts here, right of both lanes, so no line ever runs under text. */
export const LABEL_X = 124
export const TOP = 20
export const STEP = 70
export const CURVE = 26 // extra room where the path changes lane

export type PlacedStop = Stop & { x: number; y: number }
export type PathPart = { d: string; tone: Tone | 'not-needed' }
export type Ghost = { label: string; x: number; y: number }
export type RouteLayout = { stops: PlacedStop[]; paths: PathPart[]; ghosts: Ghost[]; height: number }

/**
 * One row per step, top to bottom. The steps the question did not need ("Search", "Rerank" on an SQL answer,
 * "Database" on a search answer) get rows of their own straight after the route choice, drawn grey on their lane,
 * so they never share a row (or a line) with a step that happened.
 */
export function layoutRoute(model: RouteModel): RouteLayout {
  const nn = model.notNeeded
  const stops: PlacedStop[] = []
  const ghosts: Ghost[] = []
  let y = TOP
  let prevLane: Lane | null = null
  model.stops.forEach((s, i) => {
    if (i) y += STEP + (prevLane !== s.lane ? CURVE : 0)
    stops.push({ ...s, x: LANE_X[s.lane], y })
    prevLane = s.lane
    if (nn && i === nn.from) {
      nn.labels.forEach((label) => {
        y += STEP
        ghosts.push({ label, x: LANE_X[nn.lane], y })
      })
      if (nn.labels.length) prevLane = null // the next taken stop leaves room for its curve
    }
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

  if (nn && stops[nn.from] && ghosts.length) {
    const fork = stops[nn.from]
    const x = LANE_X[nn.lane]
    const lastGhost = ghosts[ghosts.length - 1].y
    if (nn.lane === 'main') {
      const joinY = stops[nn.to]?.y ?? lastGhost
      paths.unshift({ tone: 'not-needed', d: `M${x} ${fork.y} V${Math.max(joinY, lastGhost)}` })
    } else {
      // A detour the question didn't take: out to the side lane, down past its steps, back where the path continues
      const next = stops[nn.from + 1]
      let d = `M${fork.x} ${fork.y} ${curve(fork.x, fork.y, x, ghosts[0].y)}`
      if (lastGhost > ghosts[0].y) d += ` V${lastGhost}`
      if (next) d += ' ' + curve(x, lastGhost, next.x, next.y)
      paths.unshift({ tone: 'not-needed', d })
    }
  }

  const bottom = Math.max(stops.length ? stops[stops.length - 1].y : TOP, ...ghosts.map((g) => g.y))
  return { stops, paths, ghosts, height: bottom + 40 }
}

/** Same lane: a straight line. Another lane: an S-curve over one step, then straight on (out to the side lane the
 * curve comes first, back to the main lane it comes last), so a long gap never turns into a long diagonal. */
function segment(a: { x: number; y: number }, b: { x: number; y: number }): string {
  if (a.x === b.x) return `V${b.y}`
  const span = Math.min(b.y - a.y, STEP + CURVE)
  if (span === b.y - a.y) return curve(a.x, a.y, b.x, b.y)
  return b.x > a.x ? `${curve(a.x, a.y, b.x, a.y + span)} V${b.y}` : `V${b.y - span} ${curve(a.x, b.y - span, b.x, b.y)}`
}

/** A cubic S-curve from (x1, y1) to (x2, y2): control points straight below the start and above the end. */
export function curve(x1: number, y1: number, x2: number, y2: number): string {
  const k = (y2 - y1) / 2
  return `C${x1} ${y1 + k} ${x2} ${y2 - k} ${x2} ${y2}`
}

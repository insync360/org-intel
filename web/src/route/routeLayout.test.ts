import { describe, expect, it } from 'vitest'
import { parseRecordedStream } from '../api/sse'
import sql from '../test/fixtures/stream-sql.txt?raw'
import sqlInternal from '../test/fixtures/stream-sql-internal.txt?raw'
import search from '../test/fixtures/stream-search.txt?raw'
import { routeFromEvents } from './routeFromEvents'
import { curve, LANE_X, layoutRoute } from './routeLayout'

const layout = (text: string) => layoutRoute(routeFromEvents(parseRecordedStream(text)))

/** Every cubic: the first control point straight below the start, the second straight above the end. */
function verticalTangents(d: string) {
  const tokens = d.match(/[MVC][^MVC]*/g) ?? []
  let x = NaN
  let y = NaN
  for (const t of tokens) {
    const n = t.slice(1).trim().split(/[\s,]+/).map(Number)
    if (t[0] === 'M') [x, y] = n
    else if (t[0] === 'V') y = n[0]
    else {
      const [c1x, c1y, c2x, c2y, ex, ey] = n
      expect(c1x).toBe(x)
      expect(c2x).toBe(ex)
      expect(c1y).toBeGreaterThan(y)
      expect(c2y).toBeLessThan(ey)
      ;[x, y] = [ex, ey]
    }
  }
}

describe('layoutRoute', () => {
  it('a lane change is an S-curve with vertical tangents at both ends', () => {
    expect(curve(30, 180, 96, 270)).toBe('C30 225 96 225 96 270')
    for (const text of [sql, sqlInternal, search]) layout(text).paths.forEach((p) => verticalTangents(p.d))
  })

  it('stops sit on their lane and go down the page', () => {
    const l = layout(sql)
    l.stops.forEach((s, i) => {
      expect(s.x).toBe(LANE_X[s.lane])
      if (i) expect(s.y).toBeGreaterThan(l.stops[i - 1].y)
    })
  })

  it('SQL: one lime path, the skipped search lane as a grey hairline with Search and Rerank on it', () => {
    const l = layout(sql)
    expect(l.paths.map((p) => p.tone)).toEqual(['not-needed', 'taken'])
    expect(l.ghosts.map((g) => g.label)).toEqual(['Search', 'Rerank'])
    expect(l.ghosts.every((g) => g.x === LANE_X.main)).toBe(true)
  })

  it('declined: lime until the fallback, magenta from there to the end', () => {
    const tones = layout(sqlInternal).paths.map((p) => p.tone)
    expect(tones).toEqual(['not-needed', 'taken', 'fallback'])
  })
})

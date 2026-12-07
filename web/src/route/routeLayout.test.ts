import { describe, expect, it } from 'vitest'
import { parseRecordedStream } from '../api/sse'
import sql from '../test/fixtures/stream-sql.txt?raw'
import sqlInternal from '../test/fixtures/stream-sql-internal.txt?raw'
import search from '../test/fixtures/stream-search.txt?raw'
import { routeFromEvents } from './routeFromEvents'
import { curve, LABEL_X, LANE_X, layoutRoute, STEP } from './routeLayout'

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

/** Every x a path reaches (M, C points; V keeps the x). */
function pathXs(d: string): number[] {
  const xs: number[] = []
  for (const t of d.match(/[MVC][^MVC]*/g) ?? []) {
    const n = t.slice(1).trim().split(/[\s,]+/).map(Number)
    if (t[0] === 'M') xs.push(n[0])
    if (t[0] === 'C') xs.push(n[0], n[2], n[4])
  }
  return xs
}

describe('layoutRoute: nothing overlaps (M12)', () => {
  for (const [name, text] of [['sql', sql], ['sql fallback', sqlInternal], ['search', search]] as const) {
    it(`${name}: no line reaches the label column, and every row has its own height`, () => {
      const l = layout(text)
      for (const p of l.paths) expect(Math.max(...pathXs(p.d))).toBeLessThanOrEqual(LANE_X.side)
      expect(LABEL_X - LANE_X.side).toBeGreaterThanOrEqual(20) // dot radius + gap
      const rows = [...l.stops.map((s) => s.y), ...l.ghosts.map((g) => g.y)].sort((a, b) => a - b)
      rows.slice(1).forEach((y, i) => expect(y - rows[i]).toBeGreaterThanOrEqual(STEP)) // labels never stack
      expect(l.height).toBeGreaterThan(rows[rows.length - 1])
    })
  }

  it('search: the skipped Database step has its own row on the side lane, right after the route choice', () => {
    const l = layout(search)
    const choice = l.stops.find((s) => s.kind === 'choice')!
    const next = l.stops[l.stops.indexOf(choice) + 1]
    expect(l.ghosts).toEqual([{ label: 'Database', x: LANE_X.side, y: choice.y + STEP }])
    expect(next.y).toBeGreaterThan(l.ghosts[0].y)
  })
})

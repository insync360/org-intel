import { describe, expect, it } from 'vitest'
import { parseRecordedStream } from '../api/sse'
import declined from '../test/fixtures/stream-declined.txt?raw'
import followUp from '../test/fixtures/stream-follow-up.txt?raw'
import search from '../test/fixtures/stream-search.txt?raw'
import sql from '../test/fixtures/stream-sql.txt?raw'
import sqlInternal from '../test/fixtures/stream-sql-internal.txt?raw'
import { routeFromEvents } from './routeFromEvents'

const labels = (text: string, role?: string) => routeFromEvents(parseRecordedStream(text), { roleLabel: role }).stops.map((s) => `${s.lane}:${s.label}`)

describe('routeFromEvents (real recorded traces)', () => {
  it('SQL: leaves the main lane for the database and comes back with the answer', () => {
    const m = routeFromEvents(parseRecordedStream(sql), { roleLabel: 'Procurement manager' })
    expect(labels(sql, 'Procurement manager')).toEqual([
      'main:Your question', 'main:Understood', 'main:Chose the contracts table', 'side:Wrote a read-only query',
      'side:Passed the safety check', 'side:Found 2 contracts', expect.stringMatching(/^main:Answer in \d+\.\d\d s$/),
    ])
    expect(m.stops[1].sub).toBe('as Procurement manager, confidential access')
    expect(m.outcome).toBe('answered')
    expect(m.sql).toMatch(/^SELECT .* FROM contracts/)
    expect(m.notNeeded).toEqual({ lane: 'main', labels: ['Search', 'Rerank'], from: 2, to: 6 })
  })

  it('follow-up: "Read the conversation" replaces "Understood"', () => {
    expect(labels(followUp).slice(0, 3)).toEqual(['main:Your follow-up', 'main:Read the conversation', 'main:Chose the contracts table'])
  })

  it('search: stays on the main lane; the database lane is "not needed"', () => {
    const m = routeFromEvents(parseRecordedStream(search))
    expect(m.stops.every((s) => s.lane === 'main')).toBe(true)
    expect(m.notNeeded?.lane).toBe('side')
    expect(m.sql).toBeNull()
  })

  it('declined at a lower level: red rows stop, magenta fallback, red end', () => {
    const m = routeFromEvents(parseRecordedStream(sqlInternal), { roleLabel: 'Quality engineer' })
    const tones = m.stops.map((s) => `${s.label}=${s.tone}`)
    expect(tones).toContain('0 rows at your access level=red')
    expect(tones).toContain('Fell back to search=fallback')
    expect(m.stops[m.stops.length - 1]).toMatchObject({ kind: 'end', label: 'Declined: not found', tone: 'red', sub: 'nothing relevant you can see' })
    expect(m.outcome).toBe('declined')
    expect(m.fellBack).toBe(true)
  })

  it('a database that could not answer falls back to search', () => {
    const m = routeFromEvents(parseRecordedStream(declined))
    expect(m.stops.map((s) => s.label)).toContain('Fell back to search')
    expect(m.outcome).toBe('declined')
  })

  it('while the stream is still arriving: the stops so far, no end yet', () => {
    const m = routeFromEvents(parseRecordedStream(sql).slice(0, 3))
    expect(m.outcome).toBe('running')
    expect(m.stops.some((s) => s.kind === 'end')).toBe(false)
  })
})

describe('routeFromEvents: general replies (M12)', () => {
  const ev = (step: string, extra: Record<string, unknown> = {}) => ({ step, elapsed_ms: 10, ...extra })
  it('a chat reply says no lookup was needed, with Database and Search greyed', () => {
    const answer = { question: 'hi', found: true, answer: 'Hello', citations: [], route: 'chat' }
    const m = routeFromEvents([ev('understood', { access_level: 'internal' }), ev('routed', { route: 'chat' }),
      ev('answered', { route: 'chat', answer })])
    expect(m.stops.map((s) => s.label)).toContain('A general reply')
    expect(m.notNeeded?.labels).toEqual(['Database', 'Search'])
  })
})

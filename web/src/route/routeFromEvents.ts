import type { TraceEvent } from '../api/types'

/**
 * The route panel's content, worked out from the live trace (/ask/stream events). Pure: the same events always give
 * the same route, so it is tested with streams recorded from the real API.
 *
 * Two lanes: `main` (understanding, search, rerank, the answer) and `side` (the database: query, safety check, rows).
 * A question that goes to the database leaves the main lane and comes back; the main-lane steps it skipped are drawn
 * as grey "not needed" stops beside it. Search questions show the database lane as not needed instead.
 */
export type Lane = 'main' | 'side'
export type Tone = 'taken' | 'red' | 'fallback'
export type StopKind = 'start' | 'step' | 'choice' | 'end'

export type Stop = { key: string; lane: Lane; kind: StopKind; tone: Tone; label: string; sub?: string }

export type RouteModel = {
  stops: Stop[]
  /** Steps of the other lane that this question didn't need, drawn grey beside the detour. */
  notNeeded: { lane: Lane; labels: string[]; from: number; to: number } | null
  outcome: 'running' | 'answered' | 'declined' | 'error'
  sql: string | null
  seconds: number | null
  fellBack: boolean
}

export type RouteContext = { roleLabel?: string }

const DECLINE_REASONS: Record<string, string> = {
  low_score: 'nothing relevant you can see',
  no_candidates: 'nothing you can see matched',
  llm_not_found: 'the closest passages do not say',
  llm_no_reply: 'the model gave no answer (out of room)',
  no_citation: 'the answer named no source, so it was not trusted',
  unknown_id: 'no document has that code',
}

const ROW_NOUNS: Record<string, [string, string]> = {
  contracts: ['contract', 'contracts'],
  defects: ['defect row', 'defect rows'],
  components: ['component', 'components'],
}

export function rowsLabel(count: number, tables: string[]): string {
  const [one, many] = ROW_NOUNS[tables[0]] ?? ['row', 'rows']
  return `Found ${count} ${count === 1 ? one : many}`
}

function tableChoice(tables: string[]): string {
  if (!tables.length) return 'Chose the database'
  return `Chose the ${tables.join(' and ')} table${tables.length > 1 ? 's' : ''}`
}

const str = (v: unknown) => (typeof v === 'string' ? v : '')
const num = (v: unknown) => (typeof v === 'number' ? v : 0)
const list = (v: unknown) => (Array.isArray(v) ? v.map(String) : [])

export function routeFromEvents(events: TraceEvent[], context: RouteContext = {}): RouteModel {
  const stops: Stop[] = []
  let fellBack = false
  let route = ''
  let sql: string | null = null
  let tables: string[] = []
  const tone = (t: Tone): Tone => (fellBack && t === 'taken' ? 'fallback' : t)
  const add = (s: Omit<Stop, 'key' | 'tone'> & { tone?: Tone }) =>
    stops.push({ ...s, tone: tone(s.tone ?? 'taken'), key: `${stops.length}-${s.label}` })

  const understood = events.find((e) => e.step === 'understood')
  const followUp = Boolean(understood?.follow_up)
  add({ lane: 'main', kind: 'start', label: followUp ? 'Your follow-up' : 'Your question' })

  for (const e of events) {
    switch (e.step) {
      case 'understood': {
        if (followUp) break // "Read the conversation" (rewritten) says more
        const level = str(e.access_level)
        add({ lane: 'main', kind: 'step', label: 'Understood',
              sub: context.roleLabel ? `as ${context.roleLabel}, ${level} access` : `${level} access` })
        break
      }
      case 'rewritten':
        add({ lane: 'main', kind: 'step', label: 'Read the conversation',
              sub: e.status === 'rewritten' ? 'and rewrote the question with its context' : 'the question already stood on its own' })
        break
      case 'routed': {
        route = str(e.route)
        if (route === 'sql') {
          const written = events.find((x) => x.step === 'sql_written')
          tables = list(written?.tables)
          add({ lane: 'main', kind: 'choice', label: tableChoice(tables) })
        } else if (route === 'chat') {
          add({ lane: 'main', kind: 'choice', label: 'A general reply', sub: 'no document lookup needed' })
        } else if (route === 'summary') {
          add({ lane: 'main', kind: 'choice', label: 'Chose the document summaries' })
        } else {
          add({ lane: 'main', kind: 'choice', label: 'Chose a search of the documents' })
        }
        break
      }
      case 'sql_written':
        sql = str(e.sql) || sql
        add({ lane: 'side', kind: 'step', label: num(e.attempt) > 1 ? 'Repaired the query' : 'Wrote a read-only query' })
        break
      case 'guarded':
        add(e.ok ? { lane: 'side', kind: 'step', label: 'Passed the safety check' }
                 : { lane: 'side', kind: 'step', label: 'Stopped by the safety check', sub: str(e.reason), tone: 'red' })
        break
      case 'rows_found':
        if (!e.ok) add({ lane: 'side', kind: 'step', label: 'The query failed', sub: e.retry ? 'trying once more' : '', tone: 'red' })
        else if (num(e.count) === 0) add({ lane: 'side', kind: 'step', label: '0 rows at your access level', tone: 'red' })
        else add({ lane: 'side', kind: 'step', label: rowsLabel(num(e.count), tables) })
        break
      case 'fallback':
        fellBack = true
        if (e.from_route === 'chat') route = 'search' // the general reply handed over: a normal search follows
        add({ lane: 'main', kind: 'step', label: 'Fell back to search',
              sub: e.from_route === 'summary' ? 'the summaries had no answer'
                : e.from_route === 'chat' ? 'the message needs the documents' : 'the database had no answer' })
        break
      case 'passages_found': {
        const n = num(e.count)
        const summaries = e.kind === 'summaries'
        add({ lane: 'main', kind: 'step', label: summaries ? 'Read the document summaries' : 'Searched the documents',
              sub: `${n} ${summaries ? (n === 1 ? 'summary' : 'summaries') : (n === 1 ? 'passage' : 'passages')} found`,
              tone: n === 0 ? 'red' : 'taken' })
        break
      }
      case 'reranked':
        add(e.passed ? { lane: 'main', kind: 'step', label: 'Ranked by relevance', sub: 'the best match is relevant' }
                     : { lane: 'main', kind: 'step', label: 'Ranked by relevance', sub: 'even the best match is not relevant', tone: 'red' })
        break
      case 'answered':
        add({ lane: 'main', kind: 'end', label: `Answer in ${seconds(e)} s` })
        break
      case 'declined':
        add({ lane: 'main', kind: 'end', label: 'Declined: not found', sub: DECLINE_REASONS[str(e.reason)] ?? str(e.reason), tone: 'red' })
        break
      case 'error':
        add({ lane: 'main', kind: 'end', label: 'Stopped by an error', sub: str(e.detail).slice(0, 120), tone: 'red' })
        break
    }
  }

  // The final step (later events such as "saved" or "suggested" don't change the outcome)
  const last = events.find((e) => e.step === 'answered' || e.step === 'declined' || e.step === 'error')
  const outcome = !last ? 'running' : last.step === 'answered' ? 'answered' : last.step === 'declined' ? 'declined' : 'error'
  return { stops, notNeeded: notNeeded(stops, route), outcome, sql, seconds: last && outcome !== 'running' ? Number(seconds(last)) : null, fellBack }
}

function seconds(e: TraceEvent): string {
  return (num(e.elapsed_ms) / 1000).toFixed(2)
}

/** The lane this question didn't use, shown grey from the route choice to where the path comes back. */
function notNeeded(stops: Stop[], route: string): RouteModel['notNeeded'] {
  const from = stops.findIndex((s) => s.kind === 'choice')
  if (from < 0) return null
  if (route === 'sql') {
    const lastSide = stops.reduce((at, s, i) => (s.lane === 'side' ? i : at), -1)
    if (lastSide < 0) return null
    const to = Math.min(lastSide + 1, stops.length) // where the path is back on the main lane (or will be)
    return { lane: 'main', labels: ['Search', 'Rerank'], from, to }
  }
  const to = Math.min(from + 2, stops.length)
  if (route === 'chat') return { lane: 'side', labels: ['Database', 'Search'], from, to }
  return { lane: 'side', labels: ['Database'], from, to }
}

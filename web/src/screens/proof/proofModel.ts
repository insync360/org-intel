// Turns /eval/compare and /eval/latest into the rows the Proof screen shows. Pure functions: every number on the
// page comes from here, so the tests can check them against a real saved response.
import type { CompareView, Metric, OpenItem, RunMetrics, SlimRow, TypeScore } from '../../api/types'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "2026-12-07-router-on-2" → "7 Dec 2026". */
export function runDate(run: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(run)
  if (!m) return run
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`
}

export const of = (part: number | null, whole: number | null): string =>
  part === null || whole === null ? '–' : `${part} of ${whole}`

const pct = (v: number | null): string => (v === null ? '–' : `${Math.round(v * 100)}%`)
const dec = (v: number | null, digits = 2): string => (v === null ? '–' : v.toFixed(digits))
const rate = (m: Metric): number | null =>
  m.value ?? (m.part !== null && m.whole ? m.part / m.whole : null)

export type OutcomeRow = { measure: string; means: string; off: string; on: string; better: boolean }

/** "Outcome: smart router off and on". Lower is better for wrong answers and missed answers. */
export function outcomeRows(c: CompareView): OutcomeRow[] {
  const a = c.a.metrics, b = c.b.metrics
  const row = (measure: string, means: string, m: (x: RunMetrics) => Metric, count: boolean, lowerBetter: boolean) => {
    const ma = m(a), mb = m(b)
    const pa = ma.part ?? 0, pb = mb.part ?? 0
    return {
      measure, means,
      off: count ? String(ma.part ?? '–') : of(ma.part, ma.whole),
      on: count ? String(mb.part ?? '–') : of(mb.part, mb.whole),
      better: lowerBetter ? pb < pa : pb > pa,
    }
  }
  return [
    row('Correct answers', 'judged fully correct against the known answer', (x) => x.accuracy, false, false),
    row('Wrong answers', 'contradict the known answer', (x) => x.wrong, true, true),
    row('"Not found" when the answer existed', 'missed answers', (x) => x.false_declines, true, true),
    row('Unanswerable questions declined', 'said "not found" instead of guessing', (x) => x.not_found_recall, false, false),
  ]
}

export type QualityRow = { measure: string; value: string; means: string }

/** "RAG quality metrics" for one run (router on). Rows whose number the run doesn't have are left out. */
export function qualityRows(m: RunMetrics, k: number): QualityRow[] {
  const rows: (QualityRow | null)[] = [
    m.accuracy.whole ? { measure: 'Answer accuracy', value: pct(rate(m.accuracy)),
      means: `${of(m.accuracy.part, m.accuracy.whole)} answers fully correct` } : null,
    m.recall_at_k_search.value !== null ? { measure: `Retrieval recall@${k}`, value: dec(m.recall_at_k_search.value),
      means: `right document in the top ${k} passages, on the ${m.recall_at_k_search.whole} questions answered by search` } : null,
    m.precision_at_k.value !== null ? { measure: `Retrieval precision@${k}`, value: dec(m.precision_at_k.value),
      means: `share of the ${k} passages read that come from a right document` } : null,
    m.mrr.value !== null ? { measure: 'Ranking quality (MRR)', value: dec(m.mrr.value),
      means: '1.0 = the right document is always ranked first after reranking' } : null,
    m.key_facts.value !== null ? { measure: 'Key-fact coverage', value: pct(m.key_facts.value),
      means: 'required facts present in the answer' } : null,
    m.citation_accuracy.whole ? { measure: 'Citation accuracy', value: pct(rate(m.citation_accuracy)),
      means: `${of(m.citation_accuracy.part, m.citation_accuracy.whole)} answers cite a document that holds the answer` } : null,
    m.faithfulness.whole ? { measure: 'Faithfulness', value: pct(rate(m.faithfulness)),
      means: `${of(m.faithfulness.part, m.faithfulness.whole)} answers: every claim is in the sources the model was given` } : null,
    m.not_found_precision.whole ? { measure: '"Not found" precision', value: pct(rate(m.not_found_precision)),
      means: `${of(m.not_found_precision.part, m.not_found_precision.whole)} "not found" replies were right` } : null,
    m.not_found_recall.whole ? { measure: '"Not found" recall', value: pct(rate(m.not_found_recall)),
      means: `${m.not_found_recall.part} of ${m.not_found_recall.whole} unanswerable questions caught` } : null,
  ]
  return rows.filter((r): r is QualityRow => r !== null)
}

export type TypeRow = { type: string; label: string; off: TypeScore; on: TypeScore; offPct: number; onPct: number; better: boolean }

/** "Correct answers by question type", in the order of the labels in config; types without answers are left out. */
export function typeRows(c: CompareView, labels: Record<string, string>): TypeRow[] {
  const order = Object.keys(labels)
  const position = (t: string) => (order.includes(t) ? order.indexOf(t) : order.length)
  const share = (s: TypeScore) => (s.correct !== null && s.answerable ? (100 * s.correct) / s.answerable : 0)
  return c.by_type
    .filter((t) => (t.b.answerable ?? 0) > 0)
    .sort((x, y) => position(x.failure_type) - position(y.failure_type))
    .map((t) => ({
      type: t.failure_type, label: labels[t.failure_type] ?? t.failure_type, off: t.a, on: t.b,
      offPct: share(t.a), onPct: share(t.b), better: (t.b.correct ?? 0) > (t.a.correct ?? 0),
    }))
}

export type OpenItemRow = OpenItem & { score: string }

/** Open items from config; the score is read from the run (a question type, or one question's outcome). */
export function openItemRows(items: OpenItem[], c: CompareView, rows: SlimRow[]): OpenItemRow[] {
  return items.map((item) => {
    let score = '–'
    if (item.failure_type) {
      const t = c.by_type.find((x) => x.failure_type === item.failure_type)
      if (t) score = of(t.b.correct, t.b.answerable)
    } else if (item.question) {
      const r = rows.find((x) => x.id === item.question)
      if (r) score = r.outcome.replace(/_/g, ' ')
    }
    return { ...item, score }
  })
}

/** "p50 10.2 s, p95 24.7 s" or null when the run was answered from the cache (not real latency). */
export function latencyText(m: RunMetrics, cache: string | undefined): string | null {
  if (m.latency_p50_s.value === null || cache !== 'off') return null
  return `p50 ${m.latency_p50_s.value.toFixed(1)} s, p95 ${(m.latency_p95_s.value ?? 0).toFixed(1)} s`
}

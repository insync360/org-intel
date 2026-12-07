import { describe, expect, it } from 'vitest'
import type { AppConfig, CompareView, RunView } from '../../api/types'
import appConfig from '../../test/fixtures/app-config.json'
import compareJson from '../../test/fixtures/compare.json'
import latestJson from '../../test/fixtures/latest.json'
import { latencyText, openItemRows, outcomeRows, qualityRows, runDate, typeRows } from './proofModel'

// Real responses saved from the API (router off vs on, 7 Dec 2026): the page must show exactly these numbers.
const compare = compareJson as unknown as CompareView
const latest = latestJson as unknown as RunView
const config = appConfig as unknown as AppConfig

describe('Proof numbers come from the run', () => {
  it('formats the run date', () => {
    expect(runDate('2026-12-07-router-on-2')).toBe('7 Dec 2026')
    expect(runDate('notes')).toBe('notes')
  })

  it('outcome: router off vs on', () => {
    const rows = outcomeRows(compare)
    expect(rows.map((r) => [r.off, r.on, r.better])).toEqual([
      ['28 of 48', '35 of 48', true],
      ['3', '1', true], // fewer wrong answers is better
      ['5', '2', true],
      ['6 of 6', '6 of 6', false],
    ])
  })

  it('RAG quality metrics, router on', () => {
    const rows = Object.fromEntries(qualityRows(compare.b.metrics, 5).map((r) => [r.measure, r]))
    expect(rows['Answer accuracy'].value).toBe('73%')
    expect(rows['Answer accuracy'].means).toBe('35 of 48 answers fully correct')
    expect(rows['Retrieval recall@5'].value).toBe('0.98')
    expect(rows['Retrieval recall@5'].means).toContain('on the 24 questions answered by search')
    expect(rows['Faithfulness'].value).toBe('98%')
    expect(rows['"Not found" precision'].means).toBe('6 of 8 "not found" replies were right')
  })

  it('leaves out measures an old run does not have', () => {
    const old = structuredClone(compare.b.metrics)
    old.precision_at_k = { value: null, part: null, whole: null }
    old.faithfulness = { value: null, part: null, whole: null }
    const names = qualityRows(old, 5).map((r) => r.measure)
    expect(names).not.toContain('Faithfulness')
    expect(names).not.toContain('Retrieval precision@5')
  })

  it('question types follow the config order and skip types with nothing to answer', () => {
    const rows = typeRows(compare, config.failure_type_labels)
    expect(rows[0]).toMatchObject({ label: 'Numbers and totals', offPct: 62.5, onPct: 100, better: true })
    expect(rows.map((r) => r.type)).not.toContain('unanswerable')
    const exact = rows.find((r) => r.type === 'exact_id')!
    expect(exact.better).toBe(false) // 5 of 5 both times: shown, not highlighted
  })

  it('open items read their score from the run', () => {
    const rows = openItemRows(config.open_items, compare, latest.rows)
    expect(rows.map((r) => r.score)).toEqual(['0 of 2', '2 of 4', 'partial'])
  })

  it('latency only from a run with the cache off', () => {
    const m = structuredClone(compare.b.metrics)
    m.latency_p50_s = { value: 10.24, part: null, whole: null }
    m.latency_p95_s = { value: 24.68, part: null, whole: null }
    expect(latencyText(m, 'off')).toBe('p50 10.2 s, p95 24.7 s')
    expect(latencyText(m, 'on')).toBeNull()
  })
})

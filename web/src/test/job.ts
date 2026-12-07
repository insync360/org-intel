import type { Job } from '../api/types'

/** An upload job part-way through: three stages done, facts running. Change any field with `over`. */
export function job(over: Partial<Job> = {}): Job {
  const stages = ['extract', 'classify', 'chunk', 'facts', 'summary', 'embed', 'store'].map((stage, i) => ({
    stage, status: (i < 3 ? 'done' : i === 3 ? 'running' : 'waiting') as Job['stages'][number]['status'],
    detail: i === 3 ? 'writing the defect table into the facts store' : i < 3 ? `${stage} ok` : '',
  }))
  return { job_id: 'j1', file: 'QC-2026-12.pdf', status: 'running', stages, result: null, error: '', seconds: 3.2, ...over }
}

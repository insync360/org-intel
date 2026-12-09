import { describe, expect, it } from 'vitest'
import type { Register } from '../../api/types'
import documents from '../../test/fixtures/documents.json'
import { job } from '../../test/job'
import { bytes, checkFile, plainError, duration, filterDocs, jobDetail, jobHeadline, queueSummary, timeLeft, totalsBoxes } from './knowledgeModel'

const register = documents as unknown as Register
const LIMITS = { max_mb: 20, allowed_extensions: ['.pdf'] }

describe('knowledgeModel', () => {
  it('totals strip from the real register', () => {
    expect(totalsBoxes(register.totals).map((b) => `${b.value} ${b.label}`)).toEqual([
      '30 documents in the register', '6 SOPs', '4 specifications', '55 defect rows from 11 QC reports',
      '8 contracts with their terms',
    ])
  })

  it('filters: department, type, latest revision only', () => {
    const all = { department: '', type: '', latestOnly: false }
    expect(filterDocs(register.documents, all)).toHaveLength(register.documents.length)
    const latest = filterDocs(register.documents, { ...all, latestOnly: true })
    expect(latest.every((d) => d.is_latest)).toBe(true)
    expect(latest.length).toBeLessThan(register.documents.length) // superseded revisions hidden
    const contracts = filterDocs(register.documents, { ...all, type: 'contract', department: 'procurement' })
    expect(contracts.length).toBeGreaterThan(0)
    expect(contracts.every((d) => d.doc_type === 'contract')).toBe(true)
  })

  it('the intake headline and line follow the running stage', () => {
    expect(jobHeadline(job())).toBe('Extracting facts')
    expect(jobDetail(job())).toBe('writing the defect table into the facts store')
    expect(jobHeadline(job({ status: 'failed', error: 'no text found' }))).toBe('Failed')
    expect(jobDetail(job({ status: 'failed', error: 'no text found' }))).toBe('no text found')
  })

  it('a file already stored says so, named from its file when the API gives no number', () => {
    const done = job({ status: 'done', result: { status: 'skipped', source: 'CTR-2025-014.pdf', doc_no: '', doc_type: 'contract', passages: 0, fact_rows: 0, summarized: false } })
    expect(jobHeadline(done)).toBe('Done in 3.2 s')
    expect(jobDetail(done)).toMatch(/^CTR-2025-014 is already in the register/)
  })

  it('checks files with the API limits before uploading', () => {
    expect(checkFile(new File(['x'], 'SOP-QA-009.pdf'), LIMITS)).toBeNull()
    expect(checkFile(new File(['x'], 'notes.docx'), LIMITS)).toMatch(/only \.pdf/)
    expect(checkFile(new File([new Uint8Array(21 * 1024 * 1024)], 'big.pdf'), LIMITS)).toMatch(/larger than 20 MB/)
  })
})

describe('M12.1: sizes and time left', () => {
  it('no size limit when max_mb is null', () => {
    expect(checkFile(new File([new Uint8Array(30 * 1024 * 1024)], 'big.pdf'), { max_mb: null, allowed_extensions: ['.pdf'] })).toBeNull()
  })
  it('durations read naturally', () => {
    expect([duration(40), duration(200), duration(3600), duration(5000)])
      .toEqual(['less than a minute', 'about 4 min', 'about 1 h', 'about 1 h 24 min'])
    expect([bytes(1536), bytes(5_300_000), bytes(2.5e9)]).toEqual(['2 KB', '5.1 MB', '2.33 GB'])
  })
  it('a running job past its estimate says so instead of a wrong time', () => {
    expect(timeLeft(job({ eta_seconds: 5, estimate_seconds: 60, seconds: 90 }))).toBe('taking longer than usual')
    expect(timeLeft(job({ eta_seconds: 90, estimate_seconds: 60, seconds: 10 }))).toBe('about 2 min left')
    expect(timeLeft(job({ status: 'done', eta_seconds: null }))).toBeNull()
  })
  it('the queue summary counts uploads and reading, and gives the time for all', () => {
    expect(queueSummary([], 0)).toBeNull()
    expect(queueSummary([job({ eta_seconds: 100 }), job({ status: 'queued', eta_seconds: 400 })], 2, 90))
      .toBe('2 uploading (about 2 min left to upload), 2 being read · all done in about 7 min after the uploads.'
        + ' You can use the other tabs meanwhile, but keep the browser open until the uploads finish; then the server goes on without it.')
    expect(queueSummary([job({ eta_seconds: 100 })], 0)).toBe('1 being read · all done in about 2 min.'
      + ' You can leave this page or close the browser: the server keeps going.')
  })
})

describe('M12.1: the result line', () => {
  it('names the type in words ("Other", not "default")', () => {
    const done = job({ status: 'done', result: { status: 'ingested', source: 'MFG-006.pdf', doc_no: 'MFG-006', doc_type: 'default', passages: 2, fact_rows: 0, summarized: true } })
    expect(jobDetail(done)).toBe('MFG-006 stored as Other: 2 passages, 0 fact rows, a summary.')
  })
})

describe('M12.1: errors in plain words', () => {
  it('names the common failures', () => {
    expect(plainError('ModelApiError: https://integrate.api.nvidia.com/v1/embeddings -> HTTP 422: {"error": {"message": "input rejected by content safety screening"}}'))
      .toMatch(/^the model's safety screening refused this text/)
    expect(plainError('LimitReachedError: Reached maximum number of tokens per stream.')).toMatch(/^a page was too complex/)
    expect(plainError('ModelApiError: x -> HTTP 500: oops')).toBe('the model service returned an error (HTTP 500). Try again.')
    expect(plainError('no text found in the file')).toBe('no text found in the file')
  })
})

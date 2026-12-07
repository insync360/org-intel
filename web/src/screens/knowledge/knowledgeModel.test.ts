import { describe, expect, it } from 'vitest'
import type { Register } from '../../api/types'
import documents from '../../test/fixtures/documents.json'
import { job } from '../../test/job'
import { checkFile, filterDocs, jobDetail, jobHeadline, totalsBoxes } from './knowledgeModel'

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

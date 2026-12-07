import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Job } from '../../api/types'
import documents from '../../test/fixtures/documents.json'
import graph from '../../test/fixtures/graph.json'
import { ENGINEER, mockApi, renderAt } from '../../test/render'
import { Knowledge } from './Knowledge'
import { job } from '../../test/job'

/** fetch: GET /documents, /graph and /jobs/j1 (the job goes through `steps`), POST /documents starts j1. */
function mockKnowledge(steps: Job[] = []) {
  let polls = 0
  const calls: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://test')
    calls.push(`${init?.method ?? 'GET'} ${url.pathname}`)
    const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
    if (url.pathname === '/api/documents' && init?.method === 'POST') return json({ job_id: 'j1', file: 'QC-2026-12.pdf', status: 'queued' })
    if (url.pathname === '/api/documents') return json(documents)
    if (url.pathname === '/api/graph') return json(graph)
    if (url.pathname === '/api/jobs/j1') return json(steps[Math.min(polls++, steps.length - 1)])
    return new Response('{}', { status: 404 })
  }))
  return calls
}

afterEach(() => vi.useRealTimers())

describe('Knowledge', () => {
  it('shows the totals and the register; superseded revisions are marked', async () => {
    mockKnowledge()
    renderAt(<Knowledge />, '/knowledge')
    expect(await screen.findByText('documents in the register')).toBeInTheDocument()
    const table = await screen.findByRole('table')
    const superseded = within(table).getAllByText('Superseded')
    expect(superseded.length).toBeGreaterThan(0)
    expect(superseded[0]).toHaveClass('red')
    expect(within(table).getAllByRole('link')[0]).toHaveAttribute('href', expect.stringMatching(/^\/api\/documents\/.+\/file\?access_level=confidential$/))
  })

  it('"Latest revision only" hides superseded rows', async () => {
    mockKnowledge()
    renderAt(<Knowledge />, '/knowledge')
    await screen.findByRole('table')
    await userEvent.click(screen.getByLabelText('Latest revision only'))
    expect(screen.queryByText('Superseded')).not.toBeInTheDocument()
  })

  it('the graph tab: click Ostrava to light its chain and read about it', async () => {
    mockKnowledge()
    renderAt(<Knowledge />, '/knowledge')
    await userEvent.click(await screen.findByRole('tab', { name: 'Knowledge graph' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Ostrava Precision Castings s.r.o.' }))
    expect(screen.getByRole('button', { name: 'CTR-2025-021' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'HX-4421' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('heading', { name: 'Ostrava Precision Castings s.r.o.' })).toBeInTheDocument()
    expect(screen.getByText('21 entities, 18 links')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Path' }))
    expect(screen.getByRole('img', { name: /path view/ })).toBeInTheDocument()
  })

  it('an upload shows the seven stages live, then loads the register again', async () => {
    const running = job()
    const done = job({ status: 'done', stages: running.stages.map((s) => ({ ...s, status: 'done' })),
      result: { status: 'ingested', source: 'QC-2026-12.pdf', doc_no: 'QC-2026-12', doc_type: 'qc_report', passages: 9, fact_rows: 6, summarized: true } })
    const calls = mockKnowledge([running, done])
    renderAt(<Knowledge />, '/knowledge')
    await screen.findByRole('table')
    const file = new File(['%PDF-1.4'], 'QC-2026-12.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('Choose PDFs'), { target: { files: [file] } })
    expect(await screen.findByText('Extracting facts', {}, { timeout: 3000 })).toBeInTheDocument()
    expect(await screen.findByText(/QC-2026-12 stored as qc_report: 9 passages, 6 fact rows, a summary/, {}, { timeout: 3000 })).toBeInTheDocument()
    await waitFor(() => expect(calls.filter((c) => c === 'GET /api/documents').length).toBe(2))
    expect(calls).toContain('POST /api/documents')
  })

  it('a file the API would refuse is refused at once, without uploading', async () => {
    const calls = mockKnowledge()
    renderAt(<Knowledge />, '/knowledge')
    await screen.findByRole('table')
    await act(async () => {
      fireEvent.change(screen.getByLabelText('Choose PDFs'), { target: { files: [new File(['x'], 'notes.docx')] } })
    })
    expect(screen.getByRole('alert')).toHaveTextContent(/only \.pdf files/)
    expect(calls).not.toContain('POST /api/documents')
  })
})

describe('Knowledge: admin controls (M12)', () => {
  const resetJob = (status: Job['status'], third: Job['stages'][number]['status'] = 'skipped'): Job => ({
    job_id: 'r1', file: 'Empty the knowledge base', status, result: null, error: '', seconds: 1,
    stages: [{ stage: 'clear', status: 'done', detail: 'search index and facts database emptied' },
      { stage: 'files', status: 'done', detail: '2 uploaded file(s) moved to data/removed/x' },
      { stage: 'samples', status: third, detail: 'left empty: upload your own documents' }],
  })

  it('empties the knowledge base only after RESET is typed, then shows the stages', async () => {
    const fetch = mockApi({ '/documents': documents, '/graph': graph, 'POST /admin/reset': resetJob('running', 'waiting'),
      '/jobs/r1': resetJob('done') })
    renderAt(<Knowledge />, '/knowledge')
    const zone = await screen.findByRole('region', { name: 'Danger zone' })
    await userEvent.click(within(zone).getByRole('button', { name: 'Empty the knowledge base' }))
    const go = within(zone).getByRole('button', { name: 'Empty it' })
    expect(go).toBeDisabled()
    await userEvent.type(within(zone).getByLabelText('Type RESET to confirm'), 'RESET')
    await userEvent.click(go)
    expect(await within(zone).findByText('left empty: upload your own documents')).toBeInTheDocument()
    await waitFor(() => expect(within(zone).getByText('Done')).toBeInTheDocument())
    const sent = fetch.mock.calls.find(([url, init]) => String(url).endsWith('/admin/reset') && init?.method === 'POST')!
    expect(JSON.parse(String(sent[1]?.body))).toEqual({ mode: 'empty', confirm: 'RESET' })
  })

  it('removes one revision after an inline confirm', async () => {
    const fetch = mockApi({ '/documents': documents, '/graph': graph,
      [`DELETE /documents/${encodeURIComponent(documents.documents[0].source)}`]: { doc_no: documents.documents[0].doc_no, latest_now: null } })
    renderAt(<Knowledge />, '/knowledge')
    const table = await screen.findByRole('table')
    const first = documents.documents[0]
    await userEvent.click(within(table).getByRole('button', { name: `Remove ${first.doc_no} rev ${first.version}` }))
    await userEvent.click(within(table).getByRole('button', { name: 'Remove' }))
    expect(await screen.findByRole('status')).toHaveTextContent(`Removed ${first.source}`)
    expect(fetch.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(true)
  })

  it('people who are not admins get no upload, no trash icons and no danger zone', async () => {
    mockApi({ '/documents': documents, '/graph': graph })
    renderAt(<Knowledge />, '/knowledge', ENGINEER)
    const table = await screen.findByRole('table')
    expect(within(table).queryByRole('button', { name: /^Remove/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Danger zone' })).not.toBeInTheDocument()
    expect(screen.queryByText('Add documents')).not.toBeInTheDocument()
    expect(screen.getByText(/Only an administrator can add or remove documents/)).toBeInTheDocument()
  })

  it('an empty knowledge base says so', async () => {
    mockApi({ '/documents': { ...documents, documents: [] }, '/graph': graph })
    renderAt(<Knowledge />, '/knowledge')
    expect(await screen.findByText('No documents yet')).toBeInTheDocument()
  })
})

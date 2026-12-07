import { useEffect, useRef, useState, type DragEvent } from 'react'
import { API_BASE, apiGet, apiUpload, explain } from '../../api/client'
import type { Job, Register } from '../../api/types'
import { useApi } from '../../api/useApi'
import { useAuth } from '../../auth/auth'
import { useConfig } from '../../config'
import type { Graph } from '../../graph/graphModel'
import { GraphView } from '../../graph/GraphView'
import { Frame } from '../../shell/Frame'
import {
  ALL, capital, checkFile, distinct, docNoFromFile, filterDocs, jobDetail, jobHeadline, STAGE_NAMES, totalsBoxes,
  typeLabel, type Filters,
} from './knowledgeModel'

/** How often an upload job is checked while it runs. */
export const POLL_MS = 500

/** Knowledge: what the system holds, how a new document goes in, and the graph the facts make. */
export function Knowledge() {
  const { me, level: top } = useAuth() // the server shows only what this person (or admin's "view as") may see
  const [version, setVersion] = useState(0) // bumped when an upload finishes, to load the register and graph again
  const register = useApi<Register>(`/documents?access_level=${top}&v=${version}`)
  const graph = useApi<Graph>(`/graph?access_level=${top}&v=${version}`)
  const [tab, setTab] = useState<'register' | 'graph'>('register')

  return (
    <Frame>
      <main className="main">
        <div className="title">
          <h1>Knowledge</h1>
          <p>Every document is read, sorted, cut into passages, turned into facts and linked into a graph. Each step
            below is visible while it happens.</p>
        </div>
        {register.error ? <div className="notice error" role="alert">{explain(register.error)}</div> : null}
        {register.data && (
          <div className="totals" aria-label="What the register holds">
            {totalsBoxes(register.data.totals).map((b) => (
              <div key={b.label}><strong>{b.value}</strong><span>{b.label}</span></div>
            ))}
          </div>
        )}
        {me.admin
          ? <Intake top={top} onDone={() => setVersion((v) => v + 1)} />
          : <p className="notice">You see the documents a {me.role.toLowerCase()} may see. Only an administrator can add or remove documents.</p>}
        <div className="subtabs" role="tablist" aria-label="Knowledge views">
          <button role="tab" type="button" aria-selected={tab === 'register'} onClick={() => setTab('register')}>Document register</button>
          <button role="tab" type="button" aria-selected={tab === 'graph'} onClick={() => setTab('graph')}>Knowledge graph</button>
        </div>
        {tab === 'register'
          ? register.data ? <RegisterTable data={register.data} level={top} /> : !register.error && <div className="notice">Loading the register…</div>
          : graph.error ? <div className="notice error" role="alert">{explain(graph.error)}</div>
            : graph.data ? <GraphView graph={graph.data} /> : <div className="notice">Loading the graph…</div>}
      </main>
    </Frame>
  )
}

function Intake({ top, onDone }: { top: string; onDone: () => void }) {
  const config = useConfig()
  const [queue, setQueue] = useState<File[]>([])
  const [job, setJob] = useState<Job | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const running = useRef(false)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  function add(files: FileList | null) {
    if (!files?.length) return
    const ok: File[] = []
    const bad: string[] = []
    for (const f of Array.from(files)) {
      const why = checkFile(f, config.uploads)
      if (why) bad.push(why)
      else ok.push(f)
    }
    setProblem(bad.length ? bad.join(' ') : null)
    setQueue((q) => [...q, ...ok])
  }

  /** Upload one file, then follow its job every POLL_MS until it is done or failed. */
  async function runOne(file: File) {
    try {
      const started = await apiUpload<{ job_id: string; file: string; status: Job['status'] }>('/documents', file)
      if (!alive.current) return
      setJob({ job_id: started.job_id, file: started.file, status: started.status, result: null, error: '', seconds: null,
        stages: Object.keys(STAGE_NAMES).map((stage) => ({ stage, status: 'waiting', detail: '' })) })
      for (;;) {
        await new Promise((resolve) => setTimeout(resolve, POLL_MS))
        if (!alive.current) return
        const next = await apiGet<Job>(`/jobs/${started.job_id}`)
        if (!alive.current) return
        setJob(next)
        if (next.status === 'done' || next.status === 'failed') {
          onDone()
          return
        }
      }
    } catch (error) {
      if (alive.current) setProblem(`${file.name}: ${explain(error)}`)
    }
  }

  // One file at a time: the head of the queue runs; when it finishes, the next one starts
  useEffect(() => {
    if (running.current || queue.length === 0) return
    running.current = true
    void runOne(queue[0]).finally(() => {
      running.current = false
      if (alive.current) setQueue((q) => q.slice(1))
    })
  }, [queue])

  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files) }

  return (
    <div className="intake">
      <div className={`dropzone${over ? ' over' : ''}`} onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)} onDrop={drop}>
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="upload-icon">
          <path d="M12 16V4M7 9l5-5 5 5M4 15v5h16v-5" />
        </svg>
        <h2>Add documents</h2>
        <p className="muted">Drop PDFs here or <button type="button" className="link" onClick={() => input.current?.click()}>browse</button>.
          The file name sets the type, for example SOP-QA-006 or CTR-2026-030.</p>
        <input ref={input} type="file" accept={config.uploads.allowed_extensions.join(',')} multiple hidden
          aria-label="Choose PDFs" onChange={(e) => { add(e.target.files); e.target.value = '' }} />
        {queue.length > 1 && <p className="muted small">{queue.length - 1} more waiting.</p>}
        {problem && <p className="red small" role="alert">{problem}</p>}
      </div>
      <JobPanel job={job} level={top} />
    </div>
  )
}

function JobPanel({ job, level }: { job: Job | null; level: string }) {
  if (!job) {
    return (
      <section className="job idle" aria-label="Intake">
        <p className="muted">Each new document goes through seven steps: extract, classify, chunk, facts, summary,
          embed and store. They show here, one by one, while it happens.</p>
      </section>
    )
  }
  const doc = job.result?.doc_no || docNoFromFile(job.file)
  const failed = job.status === 'failed'
  return (
    <section className={`job${failed ? ' failed' : ''}`} aria-label="Intake" aria-live="polite">
      <div className="job-head">
        <span>
          {job.status === 'done' && job.result
            ? <a className="mono strong" href={`${API_BASE}/documents/${encodeURIComponent(job.result.source)}/file?access_level=${level}`} target="_blank" rel="noreferrer">{doc}</a>
            : <span className="mono strong">{doc}</span>}
        </span>
        <span className={failed ? 'red strong' : 'lime strong'}>{jobHeadline(job)}</span>
      </div>
      <ol className="stages">
        {job.stages.map((s) => (
          <li key={s.stage} className={s.status}>
            <i aria-hidden="true" />
            <strong>{STAGE_NAMES[s.stage]?.[0] ?? s.stage}</strong>
            <span>{s.status}</span>
          </li>
        ))}
      </ol>
      <p className="small muted">{jobDetail(job)}</p>
    </section>
  )
}

function RegisterTable({ data, level }: { data: Register; level: string }) {
  const [f, setF] = useState<Filters>({ department: ALL, type: ALL, latestOnly: false })
  const rows = filterDocs(data.documents, f)
  return (
    <section className="section" aria-label="Document register">
      <div className="filters">
        <label>Department{' '}
          <select value={f.department} onChange={(e) => setF({ ...f, department: e.target.value })}>
            <option value={ALL}>All</option>
            {distinct(data.documents, 'department').map((d) => <option key={d} value={d}>{capital(d)}</option>)}
          </select>
        </label>
        <label>Type{' '}
          <select value={f.type} onChange={(e) => setF({ ...f, type: e.target.value })}>
            <option value={ALL}>All</option>
            {distinct(data.documents, 'doc_type').map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}
          </select>
        </label>
        <label><input type="checkbox" checked={f.latestOnly} onChange={(e) => setF({ ...f, latestOnly: e.target.checked })} /> Latest revision only</label>
        <span className="muted small">{rows.length} of {data.documents.length} revisions. Click a row to open the PDF.</span>
      </div>
      <div className="scroll">
        <table className="table register">
          <thead><tr><th>Doc no.</th><th>Title</th><th>Type</th><th>Rev</th><th>Effective</th><th>Status</th><th>Access</th></tr></thead>
          <tbody>
            {rows.map((d) => {
              const url = `${API_BASE}/documents/${encodeURIComponent(d.source)}/file?access_level=${level}`
              return (
                <tr key={d.source} className={d.is_latest ? undefined : 'superseded'} onClick={() => window.open(url, '_blank', 'noopener')}>
                  <td className="mono"><a href={url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>{d.doc_no}</a></td>
                  <td>{d.title}</td>
                  <td>{typeLabel(d.doc_type)}</td>
                  <td>{d.version}</td>
                  <td>{d.date ?? '–'}</td>
                  <td className={d.is_latest ? undefined : 'red'}>{capital(d.status)}</td>
                  <td>{capital(d.access_level)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

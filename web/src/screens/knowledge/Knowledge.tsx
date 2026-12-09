import { useEffect, useRef, useState, type DragEvent } from 'react'
import { API_BASE, apiGet, apiSend, apiUploadWithProgress, explain } from '../../api/client'
import type { Job, Register } from '../../api/types'
import { useApi } from '../../api/useApi'
import { useAuth } from '../../auth/auth'
import { useConfig } from '../../config'
import type { Graph } from '../../graph/graphModel'
import { GraphView } from '../../graph/GraphView'
import { Frame } from '../../shell/Frame'
import { useIntro } from '../../intro'
import {
  ALL, bytes, capital, plainError, checkFile, distinct, docNoFromFile, duration, filterDocs, jobDetail, jobHeadline, queueSummary,
  STAGE_NAMES, timeLeft, totalsBoxes, typeLabel, type Filters,
} from './knowledgeModel'

/** How often the queue is read again while something in it is moving. */
export const POLL_MS = 1000

/** Knowledge: what the system holds, how a new document goes in, and the graph the facts make. */
export function Knowledge() {
  const { me, level: top } = useAuth() // the server shows only what this person (or admin's "view as") may see
  const [version, setVersion] = useState(0) // bumped when an upload finishes, to load the register and graph again
  const register = useApi<Register>(`/documents?access_level=${top}&v=${version}`)
  const graph = useApi<Graph>(`/graph?access_level=${top}&v=${version}`)
  const [tab, setTab] = useState<'register' | 'graph'>('register')
  const { refresh } = useIntro()
  const reload = () => { setVersion((v) => v + 1); refresh() } // the Ask page's starter questions follow the documents
  const [removed, setRemoved] = useState<string | null>(null)

  async function remove(source: string) {
    const r = await apiSend<{ doc_no: string; latest_now: string | null }>('DELETE', `/documents/${encodeURIComponent(source)}`)
    setRemoved(`Removed ${source}.${r.latest_now ? ` ${r.doc_no} now answers from ${r.latest_now}.` : ''}`)
    reload()
  }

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
          ? <Intake top={top} onDone={reload} version={version} />
          : <p className="notice">You see the documents a {me.role.toLowerCase()} may see. Only an administrator can add or remove documents.</p>}
        <div className="subtabs" role="tablist" aria-label="Knowledge views">
          <button role="tab" type="button" aria-selected={tab === 'register'} onClick={() => setTab('register')}>Document register</button>
          <button role="tab" type="button" aria-selected={tab === 'graph'} onClick={() => setTab('graph')}>Knowledge graph</button>
        </div>
        {removed && <p className="lime small" role="status">{removed}</p>}
        {tab === 'register'
          ? register.data
            ? <RegisterTable data={register.data} level={top} onRemove={me.admin ? remove : undefined} />
            : !register.error && <div className="notice">Loading the register…</div>
          : graph.error ? <div className="notice error" role="alert">{explain(graph.error)}</div>
            : graph.data ? <GraphView graph={graph.data} /> : <div className="notice">Loading the graph…</div>}
        {me.admin && <DangerZone onDone={reload} />}
      </main>
    </Frame>
  )
}

type Sending = { id: number; file: File; sent: number; status: 'waiting' | 'sending'; started?: number }

/** Uploads (M12.1). The browser only sends the files, one after the other; the server keeps the queue and reads them
 *  in the background. So the list comes from the server (GET /jobs): it is all still there after another tab, a
 *  reload or a new sign-in, with a time estimate for each document and for the whole queue. */
function Intake({ top, onDone, version }: { top: string; onDone: () => void; version: number }) {
  const config = useConfig()
  const [sending, setSending] = useState<Sending[]>([])
  const [jobs, setJobs] = useState<Job[]>([])
  const [problem, setProblem] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const [tick, setTick] = useState(0) // bumped to read the queue again
  const input = useRef<HTMLInputElement>(null)
  const nextId = useRef(1)
  const doneSeen = useRef<Set<string> | null>(null) // finished jobs already counted (null until the first read)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  // After a reset (the register reloads) the server's list is clean again: read it (not on the first render)
  const firstVersion = useRef(version)
  useEffect(() => { if (version !== firstVersion.current) setTick((t) => t + 1) }, [version])

  // Read the server's queue; while anything is moving, read it again every POLL_MS
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const controller = new AbortController()
    apiGet<{ jobs: Job[] }>('/jobs?kind=upload', controller.signal)
      .then(({ jobs: list }) => {
        setJobs(list)
        const finished = list.filter((j) => j.status === 'done').map((j) => j.job_id)
        if (doneSeen.current && finished.some((id) => !doneSeen.current!.has(id))) onDone() // new documents are in
        doneSeen.current = new Set(finished)
        if (list.some((j) => j.status === 'queued' || j.status === 'running')) timer = setTimeout(() => setTick((t) => t + 1), POLL_MS)
      })
      .catch((e) => { if (!controller.signal.aborted) setProblem(explain(e)) })
    return () => { controller.abort(); clearTimeout(timer) }
  }, [tick])

  function add(files: FileList | null) {
    if (!files?.length) return
    const ok: Sending[] = []
    const bad: string[] = []
    for (const f of Array.from(files)) {
      const why = checkFile(f, config.uploads)
      if (why) bad.push(why)
      else ok.push({ id: nextId.current++, file: f, sent: 0, status: 'waiting' })
    }
    setProblem(bad.length ? bad.join(' ') : null)
    setSending((q) => [...q, ...ok])
  }

  // Send one file at a time; as soon as the server has it, the next one goes (it does not wait for the reading)
  useEffect(() => {
    if (sending.some((s) => s.status === 'sending')) return
    const next = sending.find((s) => s.status === 'waiting')
    if (!next) return
    const change = (c: Partial<Sending>) => setSending((q) => q.map((s) => (s.id === next.id ? { ...s, ...c } : s)))
    change({ status: 'sending', started: Date.now() })
    apiUploadWithProgress<Job>('/documents', next.file, (sent) => { if (alive.current) change({ sent }) })
      .then((job) => { if (alive.current) setJobs((list) => [job, ...list.filter((j) => j.job_id !== job.job_id)]) })
      .catch((e) => { if (alive.current) setProblem(`${next.file.name}: ${explain(e).replace(/^\d+: /, '')}`) })
      .finally(() => {
        if (!alive.current) return
        setSending((q) => q.filter((s) => s.id !== next.id))
        setTick((t) => t + 1)
      })
  }, [sending])

  // Closing or reloading the page would cut off a file still being sent (the server keeps everything it has)
  const busy = sending.length > 0
  useEffect(() => {
    if (!busy) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [busy])

  /** A failed upload, read again from the file the server still has. */
  async function retry(job: Job) {
    try {
      const again = await apiSend<Job>('POST', `/jobs/${job.job_id}/retry`)
      setJobs((list) => [again, ...list.filter((j) => j.job_id !== job.job_id)])
      setTick((t) => t + 1)
    } catch (e) {
      setProblem(`${job.file}: ${explain(e).replace(/^\d+: /, '')}`)
    }
  }

  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files) }
  const moving = jobs.find((j) => j.status === 'running') ?? jobs.find((j) => j.status === 'queued')
  const uploading = sending.find((s) => s.status === 'sending')
  const current = moving ?? jobs[0] ?? null
  const summary = queueSummary(jobs, sending.length, uploading ? uploadSecondsLeft(uploading, sending) : null)

  return (
    <>
      <div className="intake">
        <div className={`dropzone${over ? ' over' : ''}`} onDragOver={(e) => { e.preventDefault(); setOver(true) }}
          onDragLeave={() => setOver(false)} onDrop={drop}>
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="upload-icon">
            <path d="M12 16V4M7 9l5-5 5 5M4 15v5h16v-5" />
          </svg>
          <h2>Add documents</h2>
          <p className="muted">Drop PDFs here or <button type="button" className="link" onClick={() => input.current?.click()}>browse</button>,
            as many and as large as you like. The file name sets the type, for example SOP-QA-006 or CTR-2026-030.</p>
          <input ref={input} type="file" accept={config.uploads.allowed_extensions.join(',')} multiple hidden
            aria-label="Choose PDFs" onChange={(e) => { add(e.target.files); e.target.value = '' }} />
          {problem && <p className="red small" role="alert">{problem}</p>}
        </div>
        {!moving && uploading ? <UploadPanel item={uploading} /> : <JobPanel job={current} level={top} />}
      </div>
      {(summary || jobs.length > 1 || sending.length > 0) && (
        <section className="queue" aria-label="Upload queue">
          {summary && <p className="small lime" role="status">{summary}</p>}
          <ol className="queue-list">
            {sending.map((s) => (
              <li key={`s${s.id}`} className="queue-row sending">
                <span className="mono">{docNoFromFile(s.file.name)}</span>
                <span className="muted small">{bytes(s.file.size)}</span>
                <span className="small">{s.status === 'sending' ? uploadLine(s) : 'Waiting to upload'}</span>
                <progress max={s.file.size} value={s.sent} aria-label={`${s.file.name} upload`} />
              </li>
            ))}
            {jobs.map((j) => <QueueRow key={j.job_id} job={j} level={top} onRetry={retry} />)}
          </ol>
        </section>
      )}
    </>
  )
}

function QueueRow({ job, level, onRetry }: { job: Job; level: string; onRetry: (job: Job) => void }) {
  const doc = job.result?.doc_no || docNoFromFile(job.file)
  const done = job.status === 'done' && job.result
  const left = timeLeft(job)
  let state: string
  if (job.status === 'done') state = `Done in ${duration(job.seconds ?? 0).replace('about ', '')}`
  else if (job.status === 'failed') state = `Failed: ${plainError(job.error)}`
  else state = jobHeadline(job)
  return (
    <li className={`queue-row ${job.status}`}>
      {done
        ? <a className="mono" href={`${API_BASE}/documents/${encodeURIComponent(job.result!.source)}/file?access_level=${level}`} target="_blank" rel="noreferrer">{doc}</a>
        : <span className="mono">{doc}</span>}
      <span className="muted small">{job.pages ? `${job.pages} page${job.pages === 1 ? '' : 's'}` : ''}</span>
      <span className={`small${job.status === 'failed' ? ' red' : ''}`}>{state}</span>
      {job.status === 'failed'
        ? <button type="button" className="btn-outline small" onClick={() => onRetry(job)}>Try again</button>
        : left && job.status === 'queued' ? <span className="muted small">{left}</span> : <span />}
    </li>
  )
}

const percent = (s: Sending) => Math.floor((100 * s.sent) / Math.max(s.file.size, 1))

/** Seconds left to send this file, from the speed so far (null in the first second, before there is a speed). */
function secondsToSend(s: Sending, bytesLeft = s.file.size - s.sent): number | null {
  const elapsed = (Date.now() - (s.started ?? Date.now())) / 1000
  if (elapsed < 1 || s.sent <= 0) return null
  return bytesLeft / (s.sent / elapsed)
}

/** The file being sent plus every file still waiting to be sent, at the speed of this one. */
function uploadSecondsLeft(current: Sending, all: Sending[]): number | null {
  const waiting = all.filter((s) => s.status === 'waiting').reduce((sum, s) => sum + s.file.size, 0)
  return secondsToSend(current, current.file.size - current.sent + waiting)
}

function uploadLine(s: Sending): string {
  const left = secondsToSend(s)
  return `Uploading ${percent(s)}% (${bytes(s.sent)} of ${bytes(s.file.size)})${left != null ? ` · ${duration(left)} left` : ''}`
}

/** While a file is still being sent: the Upload step runs, the seven reading steps wait. */
function UploadPanel({ item }: { item: Sending }) {
  return (
    <section className="job" aria-label="Intake" aria-live="polite">
      <div className="job-head">
        <span className="mono strong">{docNoFromFile(item.file.name)}</span>
        <span className="lime strong">{uploadLine(item)}</span>
      </div>
      <ol className="stages">
        <li className="running"><i aria-hidden="true" /><strong>Upload</strong><span>{percent(item)}%</span></li>
        {Object.entries(STAGE_NAMES).map(([stage, [name]]) => (
          <li key={stage} className="waiting"><i aria-hidden="true" /><strong>{name}</strong><span>waiting</span></li>
        ))}
      </ol>
      <p className="small muted">{bytes(item.file.size)}. The seven reading steps start as soon as the server has the
        whole file; then it counts the pages and estimates the reading time.</p>
    </section>
  )
}

function JobPanel({ job, level }: { job: Job | null; level: string }) {
  if (!job) {
    return (
      <section className="job idle" aria-label="Intake">
        <p className="muted">Each new document is uploaded, then goes through seven steps: extract, classify, chunk,
          facts, summary, embed and store. They show here, one by one, while it happens, with the time left.</p>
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
        {job.kind !== 'task' && <li className="done"><i aria-hidden="true" /><strong>Upload</strong><span>done</span></li>}
        {job.stages.map((s) => (
          <li key={s.stage} className={s.status}>
            <i aria-hidden="true" />
            <strong>{STAGE_NAMES[s.stage]?.[0] ?? s.stage}</strong>
            <span>{s.status}</span>
          </li>
        ))}
      </ol>
      <p className="small muted">{jobDetail(job)}{job.pages ? ` ${job.pages} page${job.pages === 1 ? '' : 's'}.` : ''}</p>
    </section>
  )
}

type RemoveFn = (source: string) => Promise<void>

function RegisterTable({ data, level, onRemove }: { data: Register; level: string; onRemove?: RemoveFn }) {
  const [f, setF] = useState<Filters>({ department: ALL, type: ALL, latestOnly: false })
  const rows = filterDocs(data.documents, f)
  if (!data.documents.length) {
    return (
      <div className="empty">
        <h1>No documents yet</h1>
        <p className="muted">{onRemove ? 'Add PDFs above: each one shows its steps while it goes in.'
          : 'An administrator has not added any documents you may see.'}</p>
      </div>
    )
  }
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
          <thead><tr><th>Doc no.</th><th>Title</th><th>Type</th><th>Rev</th><th>Effective</th><th>Status</th><th>Access</th>{onRemove && <th />}</tr></thead>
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
                  {onRemove && <td className="nowrap" onClick={(e) => e.stopPropagation()}><RemoveButton source={d.source} label={`${d.doc_no} rev ${d.version}`} onRemove={onRemove} /></td>}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** A trash icon; one click asks inline ("Remove?"), a second removes. No browser dialog. */
function RemoveButton({ source, label, onRemove }: { source: string; label: string; onRemove: RemoveFn }) {
  const [asking, setAsking] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  if (!asking) {
    return (
      <button type="button" className="icon-btn" aria-label={`Remove ${label}`} title="Remove from the knowledge base"
        onClick={() => setAsking(true)}>
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" />
        </svg>
      </button>
    )
  }
  return (
    <span className="inline-form">
      <button type="button" className="btn-red" onClick={() => void onRemove(source).catch((e) => setProblem(explain(e)))}>Remove</button>
      <button type="button" className="link small" onClick={() => setAsking(false)}>Keep</button>
      {problem && <span className="red small" role="alert">{problem}</span>}
    </span>
  )
}

const RESET_STAGES: Record<string, string> = { clear: 'Clear index and facts', files: 'Move uploaded files', samples: 'Sample documents' }

/** Admin only: empty the shared knowledge base (to test with your own PDFs) or put the samples back. */
function DangerZone({ onDone }: { onDone: () => void }) {
  const [mode, setMode] = useState<'empty' | 'samples' | null>(null)
  const [word, setWord] = useState('')
  const [job, setJob] = useState<Job | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])
  const busy = job?.status === 'queued' || job?.status === 'running'

  /** Show a reset job's stages until it ends. */
  async function follow(first: Job) {
    let next = first
    while (alive.current) {
      setJob(next)
      if (next.status === 'done' || next.status === 'failed') break
      await new Promise((resolve) => setTimeout(resolve, POLL_MS))
      next = await apiGet<Job>(`/jobs/${next.job_id}`)
    }
    if (alive.current) onDone()
  }

  // M12.1: a reset still running on the server (after a reload or another sign-in) shows here again
  useEffect(() => {
    apiGet<{ jobs: Job[] }>('/jobs?kind=task')
      .then(({ jobs }) => {
        const open = jobs.find((j) => j.status === 'queued' || j.status === 'running')
        if (open && alive.current) void follow(open).catch(() => {})
      })
      .catch(() => {}) // only a convenience
  }, [])

  async function start() {
    if (!mode) return
    setProblem(null)
    try {
      const started = await apiSend<Job>('POST', '/admin/reset', { mode, confirm: word })
      setMode(null)
      setWord('')
      await follow(started)
    } catch (error) {
      if (alive.current) setProblem(explain(error).replace(/^\d+: /, ''))
    }
  }

  return (
    <section className="danger" aria-label="Danger zone">
      <h2>Danger zone</h2>
      <p className="muted">Start from a clean knowledge base to test with your own documents, or put the sample documents
        back. Uploaded files are moved to <span className="mono">data/removed</span>, never deleted. Saved chats and
        accounts are kept.</p>
      <div className="actions-row">
        <button type="button" className="btn-outline" disabled={busy} aria-pressed={mode === 'empty'} onClick={() => setMode('empty')}>Empty the knowledge base</button>
        <button type="button" className="btn-outline" disabled={busy} aria-pressed={mode === 'samples'} onClick={() => setMode('samples')}>Restore the sample documents</button>
      </div>
      {mode && (
        <form className="inline-form confirm" aria-label="Confirm reset" onSubmit={(e) => { e.preventDefault(); void start() }}>
          <label className="small">{mode === 'empty' ? 'Every document leaves the search index and the facts database.' : 'Everything is cleared, then the samples go in again.'}
            {' '}Type <b className="mono">RESET</b> to confirm:{' '}
            <input value={word} onChange={(e) => setWord(e.target.value)} aria-label="Type RESET to confirm" autoFocus />
          </label>
          <button type="submit" className="btn-red" disabled={word !== 'RESET'}>{mode === 'empty' ? 'Empty it' : 'Restore'}</button>
          <button type="button" className="link small" onClick={() => { setMode(null); setWord('') }}>Cancel</button>
        </form>
      )}
      {problem && <p className="red small" role="alert">{problem}</p>}
      {job && (
        <div className={`job${job.status === 'failed' ? ' failed' : ''}`} aria-live="polite" aria-label="Reset progress">
          <div className="job-head"><span className="strong">{job.file}</span>
            <span className={job.status === 'failed' ? 'red strong' : 'lime strong'}>{capital(job.status)}</span></div>
          <ol className="stages">
            {job.stages.map((s) => (
              <li key={s.stage} className={s.status}><i aria-hidden="true" /><strong>{RESET_STAGES[s.stage] ?? s.stage}</strong>
                <span>{s.detail || s.status}</span></li>
            ))}
          </ol>
          {job.error && <p className="red small">{job.error}</p>}
        </div>
      )}
    </section>
  )
}

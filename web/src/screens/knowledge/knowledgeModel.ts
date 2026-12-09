import type { Job, RegisterDoc, RegisterTotals } from '../../api/types'

/** The five boxes at the top: what the register holds. */
export function totalsBoxes(t: RegisterTotals): { value: number; label: string }[] {
  const defects = t.facts.defects
  const contracts = t.facts.contracts
  return [
    { value: t.documents, label: 'documents in the register' },
    { value: t.by_type.sop ?? 0, label: 'SOPs' },
    { value: t.by_type.spec ?? 0, label: 'specifications' },
    { value: defects?.rows ?? 0, label: `defect rows from ${defects?.documents ?? 0} QC reports` },
    { value: contracts?.rows ?? 0, label: 'contracts with their terms' },
  ]
}

export const STAGE_NAMES: Record<string, [string, string]> = {
  extract: ['Extract', 'Extracting text'],
  classify: ['Classify', 'Classifying'],
  chunk: ['Chunk', 'Cutting into passages'],
  facts: ['Facts', 'Extracting facts'],
  summary: ['Summary', 'Writing the summary'],
  embed: ['Embed', 'Embedding passages'],
  store: ['Store', 'Storing'],
}

/** The headline on the right of the intake panel: what is happening now. */
export function jobHeadline(job: Job): string {
  if (job.status === 'done') return `Done in ${job.seconds?.toFixed(1) ?? '–'} s`
  if (job.status === 'failed') return 'Failed'
  const left = timeLeft(job)
  if (job.status === 'queued') return `Waiting to start${left ? ` · ${left}` : ''}`
  const running = job.stages.find((s) => s.status === 'running')
  const now = running ? STAGE_NAMES[running.stage]?.[1] ?? running.stage : 'Working'
  return left ? `${now} · ${left}` : now
}

/** "about 3 min left", from the server's estimate; "taking longer than usual" once it is past it. */
export function timeLeft(job: Job): string | null {
  if (job.status === 'done' || job.status === 'failed' || job.eta_seconds == null) return null
  const late = job.status === 'running' && job.estimate_seconds != null && (job.seconds ?? 0) > job.estimate_seconds
  if (late) return 'taking longer than usual'
  return `${duration(job.eta_seconds)} left`
}

/** 40 → "less than a minute"; 200 → "about 4 min"; 5000 → "about 1 h 24 min". */
export function duration(seconds: number): string {
  if (seconds < 60) return 'less than a minute'
  const minutes = Math.ceil(seconds / 60)
  if (minutes < 60) return `about ${minutes} min`
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return `about ${h} h${m ? ` ${m} min` : ''}`
}

/** 1536 → "2 KB"; 5_300_000 → "5.1 MB"; 2.5e9 → "2.33 GB". */
export function bytes(n: number): string {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`
  return `${(n / 1024 ** 3).toFixed(2)} GB`
}

/** One line over the queue: what is still happening and when all of it should be done. */
export function queueSummary(jobs: Job[], sending: number, uploadSeconds: number | null = null): string | null {
  const active = jobs.filter((j) => j.status === 'queued' || j.status === 'running')
  if (!active.length && !sending) return null
  const parts: string[] = []
  if (sending) parts.push(`${sending} uploading${uploadSeconds != null ? ` (${duration(uploadSeconds)} left to upload)` : ''}`)
  if (active.length) parts.push(`${active.length} being read`)
  const last = Math.max(...active.map((j) => j.eta_seconds ?? -1), -1)
  const known = active.every((j) => j.eta_seconds != null)
  const when = active.length && known ? ` · all done in ${duration(last)}${sending ? ' after the uploads' : ''}` : ''
  const leave = sending
    ? ' You can use the other tabs meanwhile, but keep the browser open until the uploads finish; then the server goes on without it.'
    : ' You can leave this page or close the browser: the server keeps going.'
  return parts.join(', ') + when + '.' + leave
}

/** The line of text under the stages: the latest stage's detail, or the error, or the result. */
export function jobDetail(job: Job): string {
  if (job.status === 'failed') return plainError(job.error) || 'The file could not be read.'
  if (job.status === 'done' && job.result) {
    const r = { ...job.result, doc_no: job.result.doc_no || docNoFromFile(job.result.source || job.file) }
    if (r.status === 'skipped') return `${r.doc_no} is already in the register with the same content, so nothing new was stored.`
    return `${r.doc_no} stored as ${typeLabel(r.doc_type)}: ${r.passages} passages, ${r.fact_rows} fact rows${r.summarized ? ', a summary' : ''}.`
  }
  const latest = [...job.stages].reverse().find((s) => s.status !== 'waiting' && s.detail)
  return latest?.detail ?? 'Queued.'
}

/** "QC-2026-11.pdf" → "QC-2026-11": the document number the file name sets. */
export const docNoFromFile = (file: string) => file.replace(/\.pdf$/i, '')

export type Filters = { department: string; type: string; latestOnly: boolean }
export const ALL = ''

export function filterDocs(docs: RegisterDoc[], f: Filters): RegisterDoc[] {
  return docs
    .filter((d) => (f.department === ALL || d.department === f.department) && (f.type === ALL || d.doc_type === f.type)
      && (!f.latestOnly || d.is_latest))
    .sort((a, b) => a.doc_no.localeCompare(b.doc_no) || Number(b.version) - Number(a.version))
}

export const distinct = (docs: RegisterDoc[], key: 'department' | 'doc_type') => [...new Set(docs.map((d) => d[key]))].sort()

const TYPE_LABELS: Record<string, string> = { sop: 'SOP', spec: 'Specification', qc_report: 'QC report', contract: 'Contract', default: 'Other' }
export const typeLabel = (t: string) => TYPE_LABELS[t] ?? t
export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, ' ')

/** The same limits the API enforces (from /app/config), checked before uploading so the answer is instant. */
export function checkFile(file: File, limits: { max_mb: number | null; allowed_extensions: string[] }): string | null {
  const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
  if (!limits.allowed_extensions.includes(ext)) return `${file.name}: only ${limits.allowed_extensions.join(', ')} files can be added.`
  if (limits.max_mb != null && file.size > limits.max_mb * 1024 * 1024) return `${file.name} is larger than ${limits.max_mb} MB.`
  return null
}

/** A job's error in plain words (the raw text stays in the server log). */
export function plainError(error: string): string {
  if (/safety screening/i.test(error)) return "the model's safety screening refused this text. Try again: refused passages are now left out."
  if (/LimitReachedError/.test(error)) return 'a page was too complex to read. Try again: such pages are now left out.'
  if (/HTTP 429|rate/i.test(error)) return 'the model service is busy (rate limit). Try again in a minute.'
  if (/ModelApiError/.test(error)) return `the model service returned an error (${error.match(/HTTP \d+/)?.[0] ?? 'unknown'}). Try again.`
  return error
}

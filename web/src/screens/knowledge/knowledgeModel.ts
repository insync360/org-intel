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
  if (job.status === 'queued') return 'Waiting to start'
  const running = job.stages.find((s) => s.status === 'running')
  return running ? STAGE_NAMES[running.stage]?.[1] ?? running.stage : 'Working'
}

/** The line of text under the stages: the latest stage's detail, or the error, or the result. */
export function jobDetail(job: Job): string {
  if (job.status === 'failed') return job.error || 'The file could not be read.'
  if (job.status === 'done' && job.result) {
    const r = { ...job.result, doc_no: job.result.doc_no || docNoFromFile(job.result.source || job.file) }
    if (r.status === 'skipped') return `${r.doc_no} is already in the register with the same content, so nothing new was stored.`
    return `${r.doc_no} stored as ${r.doc_type}: ${r.passages} passages, ${r.fact_rows} fact rows${r.summarized ? ', a summary' : ''}.`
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
export function checkFile(file: File, limits: { max_mb: number; allowed_extensions: string[] }): string | null {
  const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
  if (!limits.allowed_extensions.includes(ext)) return `${file.name}: only ${limits.allowed_extensions.join(', ')} files can be added.`
  if (file.size > limits.max_mb * 1024 * 1024) return `${file.name} is larger than ${limits.max_mb} MB.`
  return null
}

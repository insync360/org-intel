// Shapes of the API's JSON (see src/org_intel/api/app.py). Only the fields the pages use.

export type Role = { label: string; access_level: string }
export type OpenItem = { item: string; fix: string; status: string; failure_type: string | null; question: string | null }
export type ExampleQuestion = { text: string; shows: string }

/** M12.1: GET /app/intro. documents null: written from config (intro switched off). */
export type Intro = { site: string; about: string; questions: string[]; documents: number | null }

export type AppConfig = {
  brand: string
  site: string
  roles: Role[]
  default_role: string | null
  access_levels: string[]
  default_access_level: string
  failure_type_labels: Record<string, string>
  open_items: OpenItem[]
  example_questions: ExampleQuestion[]
  models: { facts_summary: string; router_sql_answer: string; rewrite: string; embed: string; rerank: string }
  proof: { baseline: string; current: string; regression_upto: number }
  k: number
  uploads: { max_mb: number | null; allowed_extensions: string[] }
}

/** One Proof number: value (a rate or score) and/or "part of whole". null = the run doesn't have it. */
export type Metric = { value: number | null; part: number | null; whole: number | null }

export type RunMeta = {
  run: string
  routing?: string
  questions?: number
  judge_model?: string | null
  git_commit?: string
  cache?: string
}

export type MetricName =
  | 'accuracy' | 'wrong' | 'false_declines' | 'recall_at_k_search' | 'mrr' | 'key_facts' | 'citation_accuracy'
  | 'not_found_precision' | 'not_found_recall' | 'precision_at_k' | 'faithfulness' | 'latency_p50_s' | 'latency_p95_s'

export type RunMetrics = Record<MetricName, Metric>

export type CompareView = {
  a: { meta: RunMeta; metrics: RunMetrics }
  b: { meta: RunMeta; metrics: RunMetrics }
  same_questions: boolean
  by_type: { failure_type: string; n: number; a: TypeScore; b: TypeScore }[]
  flips: { id: string; before: string; after: string; better: boolean; worse: boolean }[]
  regressions: { id: string }[]
}
export type TypeScore = { correct: number | null; answerable: number | null }

export type SlimRow = { id: string; failure_type: string; question: string; outcome: string; route: string }
export type RunView = { meta: RunMeta; metrics: RunMetrics; rows: SlimRow[] }

export type RegisterTotals = {
  documents: number
  by_type: Record<string, number>
  by_department: Record<string, number>
  facts: Record<string, { rows: number; documents: number }>
}

// --- M9 part B: answers and the live trace (POST /ask/stream) ---------------------------------------------------

export type Citation = { n: number; source: string; doc_no: string; version: string; page: number; title: string; snippet: string }

export type Answer = {
  question: string
  found: boolean
  answer: string
  citations: Citation[]
  declined_reason: string | null
  route: string
  rewritten_question: string | null
  debug: Record<string, unknown>
  /** M12: when declined, the closest passages the person may see (the documents mention it but don't answer). */
  related?: Citation[]
}

/** M12: a saved chat (GET /chats) and one stored turn (GET /chats/{id}). */
export type ChatSummary = { id: string; title: string; created_at: string; updated_at: string }
export type StoredMessage = {
  id: number
  question: string
  answer: Answer
  events: TraceEvent[]
  access_level: string
  feedback: number | null
  comment: string | null
  created_at: string
}

/** One server-sent event from /ask/stream: `step` names it; the rest depends on the step. */
export type TraceEvent = { step: string; elapsed_ms: number; [detail: string]: unknown }

// --- M9 part C: the register and upload jobs (GET /documents, POST /documents, GET /jobs/{id}) -------------------

export type RegisterDoc = {
  source: string
  doc_no: string
  title: string
  department: string
  doc_type: string
  version: string
  date: string | null
  is_latest: boolean
  access_level: string
  status: string
}
export type Register = { documents: RegisterDoc[]; totals: RegisterTotals }

export type StageStatus = 'waiting' | 'running' | 'done' | 'skipped' | 'failed'
export type Job = {
  job_id: string
  file: string
  status: 'queued' | 'running' | 'done' | 'failed'
  stages: { stage: string; status: StageStatus; detail: string }[]
  result: { status: string; source: string; doc_no: string; doc_type: string; passages: number; fact_rows: number; summarized: boolean } | null
  error: string
  seconds: number | null
  // M12.1: the server's queue and its time estimates
  kind?: 'upload' | 'task'
  pages?: number | null
  estimate_seconds?: number | null // how long this one takes once it starts
  eta_seconds?: number | null // seconds until this one is finished, counting the jobs ahead of it
  created?: number
}

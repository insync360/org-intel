import type { Answer, ChatSummary, Citation, StoredMessage, TraceEvent } from '../../api/types'

/** One question in the chat, with everything that happened while it was answered. */
export type Turn = {
  id: number
  question: string
  level: string
  roleLabel: string
  events: TraceEvent[]
  answer?: Answer
  error?: string
  stopped?: boolean // the person pressed Stop: shown, but not saved
  messageId?: number // set once the turn is saved (feedback needs it)
  saveFailed?: boolean
  feedback?: number | null
}

export type Inline = { text: string } | { strong: string } | { cite: number }

/** "Torque is 52 Nm [1][2]." → text and numbered citation marks (and **bold** where the model used it). */
export function inlineParts(text: string): Inline[] {
  const parts: Inline[] = []
  const pattern = /\*\*(.+?)\*\*|\[(\d+(?:\s*,\s*\d+)*)\]/g
  let at = 0
  for (let m; (m = pattern.exec(text)); ) {
    if (m.index > at) parts.push({ text: text.slice(at, m.index) })
    if (m[1] !== undefined) parts.push({ strong: m[1] })
    else m[2].split(',').forEach((n) => parts.push({ cite: Number(n.trim()) }))
    at = m.index + m[0].length
  }
  if (at < text.length) parts.push({ text: text.slice(at) })
  return parts
}

/**
 * Search answers carry [n] marks; SQL answers name documents instead ("… in CTR-2026-003.pdf"). Give every answer
 * the same numbered marks: a cited document's name gets its number, and an answer that names none gets them at the end.
 */
export function withCitationMarks(text: string, citations: Citation[]): string {
  if (!citations.length || /\[\d+(?:\s*,\s*\d+)*\]/.test(text)) return text
  let out = text
  for (const c of citations) {
    const name = new RegExp(`${escape(c.source)}|${escape(c.doc_no)}(?![\w-])`, 'g')
    out = out.replace(name, `${c.doc_no.replace(/-/g, '\u2011')} [${c.n}]`) // non-breaking hyphens: one line
  }
  return out === text ? `${text} ${citations.map((c) => `[${c.n}]`).join('')}` : out
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

export type Block = { kind: 'p'; text: string } | { kind: 'list'; items: string[] }

/** Paragraphs and "- item" lists, as the model writes them. */
export function blocks(text: string): Block[] {
  const out: Block[] = []
  for (const line of text.split('\n').map((l) => l.trim()).filter(Boolean)) {
    const item = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/)
    const last = out[out.length - 1]
    if (item) {
      if (last?.kind === 'list') last.items.push(item[1])
      else out.push({ kind: 'list', items: [item[1]] })
    } else out.push({ kind: 'p', text: line })
  }
  return out
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** The record table beside an answer: where it came from, how many documents, which access, how long. */
export function recordRows(turn: Turn): [string, string][] {
  const a = turn.answer
  if (!a) return []
  const tables = (turn.events.find((e) => e.step === 'sql_written')?.tables as string[] | undefined) ?? []
  const from = a.route === 'sql' ? `${capital(tables[0] ?? 'database')} table` : a.route === 'summary' ? 'Document summaries'
    : a.route === 'chat' ? 'General conversation' : 'Document passages'
  const docs = new Set(a.citations.map((c) => c.doc_no)).size
  const final = turn.events.find((e) => e.step === 'answered' || e.step === 'declined')
  return [
    ['Answered from', from],
    ['Sources', `${docs} document${docs === 1 ? '' : 's'}`],
    ['Access', capital(turn.level)],
    ['Time', final ? `${(final.elapsed_ms / 1000).toFixed(2)} s` : '–'],
  ]
}

/** The red headline of a declined answer. M12.1: only an access-level decline mentions access. */
export function declineHeadline(answer: Answer): string {
  if (answer.declined_reason === 'llm_no_reply') return 'No answer this time'
  if (['llm_not_found', 'no_citation', 'unknown_id'].includes(answer.declined_reason ?? '')) return 'Not found in the documents'
  return 'Not found in the documents you can access'
}

/** Why an answer was declined, in words a user can act on. */
export function declineText(answer: Answer): string {
  switch (answer.declined_reason) {
    case 'unknown_id':
      return 'No document mentions that code. Check the part or document number.'
    case 'llm_no_reply':
      return 'The model ran out of room before it wrote the answer. Ask again, or ask one thing at a time.'
    case 'llm_not_found':
    case 'no_citation':
      return 'The closest passages do not answer this, so no answer was made up.'
    default:
      return 'Nothing you can see answers this. Access rules are enforced by the database itself, so no wording of the question can get around them.'
  }
}

/** A saved chat, back as turns: the same answer, route and rating as when it was asked. */
export function turnsFromChat(messages: StoredMessage[], roleLabel: string): Turn[] {
  return messages.map((m, i) => ({
    id: -(i + 1), // saved turns get negative ids; new ones count up from 1
    question: m.question,
    level: m.access_level,
    roleLabel,
    events: m.events,
    answer: m.answer,
    messageId: m.id,
    feedback: m.feedback,
  }))
}

/** Suggested next questions the server sent after the answer (M12), if any. */
export function suggestionsOf(turn: Turn): string[] {
  const e = turn.events.find((x) => x.step === 'suggested')
  return Array.isArray(e?.questions) ? (e.questions as unknown[]).map(String) : []
}

/** The sidebar: chats grouped Today / Yesterday / Previous 7 days / Older, newest first. */
export function groupChats(chats: ChatSummary[], now: Date = new Date()): { label: string; chats: ChatSummary[] }[] {
  const day = 86_400_000
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const groups: [string, (t: number) => boolean][] = [
    ['Today', (t) => t >= today],
    ['Yesterday', (t) => t >= today - day && t < today],
    ['Previous 7 days', (t) => t >= today - 7 * day && t < today - day],
    ['Older', (t) => t < today - 7 * day],
  ]
  const sorted = [...chats].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
  return groups
    .map(([label, test]) => ({ label, chats: sorted.filter((c) => test(new Date(c.updated_at).getTime())) }))
    .filter((g) => g.chats.length)
}

/** What "Copy" puts on the clipboard: the answer, then its sources by number. */
export function copyText(answer: Answer): string {
  const text = withCitationMarks(answer.answer, answer.citations).replace(/\*\*/g, '').replace(/‑/g, '-')
  const sources = sourceCards(answer).map((c) => `[${c.n}] ${c.doc_no}${c.version ? ` Rev ${c.version}` : ''}, page ${c.page}: ${c.title}`)
  return sources.length ? `${text}\n\nSources:\n${sources.join('\n')}` : text
}

/** One card per document cited, in citation order. */
export function sourceCards(answer: Answer | undefined): Citation[] {
  if (!answer) return []
  const seen = new Set<string>()
  return answer.citations.filter((c) => (seen.has(c.source) ? false : (seen.add(c.source), true)))
}

/** The PDF behind a citation, opened at the cited page (the same access level the answer used). */
export function fileUrl(c: Citation, level: string, base: string): string {
  return `${base}/documents/${encodeURIComponent(c.source)}/file?access_level=${encodeURIComponent(level)}#page=${c.page}`
}

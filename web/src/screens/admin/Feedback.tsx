import { explain } from '../../api/client'
import { useApi } from '../../api/useApi'

export type FeedbackItem = {
  message_id: number
  username: string
  question: string
  answer: string
  found: boolean
  declined_reason: string | null
  comment: string | null
  access_level: string
  created_at: string
}

const REASONS: Record<string, string> = {
  low_score: 'nothing close enough',
  no_candidates: 'no passages',
  llm_not_found: 'the passages did not say',
  llm_no_reply: 'the model gave no answer',
  no_citation: 'answer without a source',
  unknown_id: 'unknown code',
}

/** Answers people rated 👎, or questions the documents could not answer: what to add or fix next. */
export function Feedback({ kind }: { kind: 'down' | 'unanswered' }) {
  const list = useApi<{ items: FeedbackItem[] }>(`/admin/feedback?kind=${kind}`)
  if (list.error) return <div className="notice error" role="alert">{explain(list.error)}</div>
  if (!list.data) return <div className="notice">Loading…</div>
  const items = list.data.items
  if (!items.length) {
    return <div className="notice">{kind === 'down' ? 'No answer has been rated not helpful yet.' : 'Every question so far had an answer.'}</div>
  }
  return (
    <section className="section" aria-label={kind === 'down' ? 'Rated not helpful' : 'Unanswered questions'}>
      <p className="muted small">{items.length} {kind === 'down' ? 'answers rated not helpful' : 'questions without an answer'},
        newest first. {kind === 'unanswered' && 'Each one is a gap in the documents, or a question to phrase another way.'}</p>
      <div className="scroll">
        <table className="table">
          <thead><tr><th>When</th><th>Who</th><th>Question</th><th>{kind === 'down' ? 'Answer and comment' : 'Why'}</th><th>Level</th></tr></thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.message_id}>
                <td className="nowrap">{new Date(i.created_at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })}</td>
                <td className="mono">{i.username}</td>
                <td>{i.question}</td>
                <td>
                  {kind === 'down'
                    ? <>{i.answer.slice(0, 220)}{i.answer.length > 220 ? '…' : ''}{i.comment && <><br /><em className="muted">“{i.comment}”</em></>}</>
                    : REASONS[i.declined_reason ?? ''] ?? i.declined_reason ?? '–'}
                </td>
                <td>{i.access_level}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

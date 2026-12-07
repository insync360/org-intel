import { useMemo, useRef, useState, type FormEvent } from 'react'
import { API_BASE, explain } from '../../api/client'
import { askStream } from '../../api/sse'
import type { Answer, TraceEvent } from '../../api/types'
import { useConfig } from '../../config'
import { routeFromEvents } from '../../route/routeFromEvents'
import { RoutePanel } from '../../route/RoutePanel'
import { Frame } from '../../shell/Frame'
import { blocks, declineText, withCitationMarks, fileUrl, historyFor, inlineParts, recordRows, sourceCards, type Turn } from './askModel'

/** Ask: a chat with memory, a role switch, numbered citations, and the route each answer took. */
export function Ask() {
  const config = useConfig()
  const roles = config.roles
  const [role, setRole] = useState(roles.find((r) => r.label === config.default_role) ?? roles[0])
  const [turns, setTurns] = useState<Turn[]>([])
  const [shown, setShown] = useState<number | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const nextId = useRef(1)
  const controller = useRef<AbortController | null>(null)

  async function ask(question: string, level: string, roleLabel: string, earlier: Turn[]) {
    const id = nextId.current++
    const turn: Turn = { id, question, level, roleLabel, events: [] }
    setTurns([...earlier, turn])
    setShown(id)
    setBusy(true)
    controller.current?.abort()
    const abort = (controller.current = new AbortController())
    const update = (change: (t: Turn) => Turn) => setTurns((all) => all.map((t) => (t.id === id ? change(t) : t)))
    try {
      const answer = await askStream({ question, access_level: level, history: historyFor(earlier) },
        (e: TraceEvent) => update((t) => ({ ...t, events: [...t.events, e] })), abort.signal)
      update((t) => ({ ...t, answer }))
    } catch (error) {
      if (!abort.signal.aborted) update((t) => ({ ...t, error: explain(error) }))
    } finally {
      if (controller.current === abort) setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const q = text.trim()
    if (q.length < 3 || busy) return
    setText('')
    void ask(q, role.access_level, role.label, turns)
  }

  function switchRole(label: string) {
    const next = roles.find((r) => r.label === label)
    if (!next || next.label === role.label) return
    setRole(next)
    // The latest question again, at the new access level, with the same conversation before it
    const last = turns[turns.length - 1]
    if (last && !busy) void ask(last.question, next.access_level, next.label, turns.slice(0, -1))
  }

  function newChat() {
    controller.current?.abort()
    setTurns([])
    setShown(null)
    setBusy(false)
  }

  const shownTurn = turns.find((t) => t.id === shown) ?? null
  const route = useMemo(() => (shownTurn ? routeFromEvents(shownTurn.events, { roleLabel: shownTurn.roleLabel }) : null),
    [shownTurn])

  const header = (
    <>
      <span className="muted small">Asking as</span>
      <div className="segmented" role="group" aria-label="Asking as">
        {roles.map((r) => (
          <button key={r.label} type="button" aria-pressed={r.label === role.label} onClick={() => switchRole(r.label)}>
            {r.label}
          </button>
        ))}
      </div>
      <button type="button" className="btn-white" onClick={newChat}>New chat</button>
    </>
  )

  return (
    <Frame headerRight={header}>
      <div className="split">
        <main className="main chat">
          {turns.length === 0 ? (
            <section className="empty">
              <h1>New conversation</h1>
              <p className="muted">Ask about SOPs, specifications, QC reports or contracts. Follow-up questions keep the
                context of this conversation until you start a new chat.</p>
              <div className="examples">
                {config.example_questions.map((q) => (
                  <button key={q.text} type="button" className="btn-outline" onClick={() => void ask(q.text, role.access_level, role.label, [])}>
                    {q.text}
                  </button>
                ))}
              </div>
            </section>
          ) : (
            turns.map((t, i) => (
              <TurnView key={t.id} turn={t} first={i === 0} shown={t.id === shown} onShow={() => setShown(t.id)} />
            ))
          )}
          {shownTurn?.answer && sourceCards(shownTurn.answer).length > 0 && (
            <section className="section" aria-label="Sources">
              <h2>Sources</h2>
              <div className="sources">
                {sourceCards(shownTurn.answer).map((c) => (
                  <a key={c.source} className="source" href={fileUrl(c, shownTurn.level, API_BASE)} target="_blank" rel="noreferrer">
                    <span className="cite">{c.n}</span>
                    <span><span className="mono">{c.doc_no}</span><br /><span className="muted small">{c.title}</span></span>
                  </a>
                ))}
              </div>
            </section>
          )}
          <form className="ask-form" onSubmit={submit}>
            <input aria-label="Question" placeholder="Ask a question or a follow-up" value={text} maxLength={1000}
              onChange={(e) => setText(e.target.value)} />
            <button type="submit" className="btn-lime" disabled={busy || text.trim().length < 3}>{busy ? 'Asking…' : 'Ask'}</button>
          </form>
        </main>
        <RoutePanel model={route} question={shownTurn?.question ?? null} />
      </div>
    </Frame>
  )
}

function TurnView({ turn, first, shown, onShow }: { turn: Turn; first: boolean; shown: boolean; onShow: () => void }) {
  const a = turn.answer
  const Heading = first ? 'h1' : 'h2'
  const routeButton = (
    <button type="button" className={shown ? 'btn-lime small' : 'btn-outline-lime small'} onClick={onShow} aria-pressed={shown}>
      {shown ? 'Route shown' : 'Show route'}
    </button>
  )
  return (
    <article className="turn" aria-label={turn.question}>
      <Heading className={first ? 'q-first' : 'q-next'}>{turn.question}</Heading>
      {turn.error ? (
        <section className="answer declined" role="alert">
          <div><strong className="red">The answer failed</strong><p>{turn.error}</p></div>
          {routeButton}
        </section>
      ) : !a ? (
        <section className="answer pending" aria-busy="true">
          <p className="muted">Working it out… the route on the right fills in step by step.</p>
          {routeButton}
        </section>
      ) : !a.found ? (
        <section className="answer declined">
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" className="tag-icon" aria-hidden="true">
            <path d="M20 12l-8 8-9-9V3h8l9 9z" /><circle cx="7.5" cy="7.5" r="1.5" />
          </svg>
          <div className="answer-body">
            <strong className="red">Not found in the documents you can access</strong>
            <p>{declineText(a)}</p>
          </div>
          {routeButton}
        </section>
      ) : (
        <section className="answer">
          <div className="answer-body">
            {a.rewritten_question && (
              <p className="muted small">Read with the conversation as: {a.rewritten_question}</p>
            )}
            <AnswerText answer={a} />
          </div>
          <div className="answer-side">
            {routeButton}
            {first && (
              <table className="record" aria-label="Answer record">
                <tbody>{recordRows(turn).map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody>
              </table>
            )}
          </div>
        </section>
      )}
    </article>
  )
}

function AnswerText({ answer }: { answer: Answer }) {
  return (
    <>
      {blocks(withCitationMarks(answer.answer, answer.citations)).map((b, i) =>
        b.kind === 'p' ? <p key={i}><Inline text={b.text} /></p> : (
          <ol key={i} className="answer-list">{b.items.map((item, j) => <li key={j}><Inline text={item} /></li>)}</ol>
        ))}
    </>
  )
}

function Inline({ text }: { text: string }) {
  return (
    <>
      {inlineParts(text).map((p, i) =>
        'cite' in p ? <span key={i} className="cite" aria-label={`source ${p.cite}`}>{p.cite}</span>
          : 'strong' in p ? <strong key={i}>{p.strong}</strong> : <span key={i}>{p.text}</span>)}
    </>
  )
}

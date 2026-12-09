import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useParams } from 'react-router-dom'
import { API_BASE, apiGet, apiSend, explain } from '../../api/client'
import { askStream } from '../../api/sse'
import type { Answer, ChatSummary, Citation, StoredMessage, TraceEvent } from '../../api/types'
import { useAuth } from '../../auth/auth'
import { useConfig } from '../../config'
import { routeFromEvents } from '../../route/routeFromEvents'
import { RoutePanel } from '../../route/RoutePanel'
import { Frame } from '../../shell/Frame'
import {
  blocks, copyText, declineText, fileUrl, inlineParts, recordRows, sourceCards, suggestionsOf, turnsFromChat,
  withCitationMarks, type Turn,
} from './askModel'
import { ChatSidebar } from './ChatSidebar'
import { useScreenNavigate } from '../../shell/KeepAlive'
import { useIntro } from '../../intro'

/**
 * Ask: saved chats in a sidebar, a conversation with memory, numbered citations, and the route each answer took.
 * The URL names the chat (/c/<id>), so a reload, another tab or the back button bring it back.
 */
export function Ask() {
  const config = useConfig()
  const { me, level } = useAuth()
  const { intro, loading: introLoading } = useIntro() // M12.1: starter questions from the documents themselves
  const { chatId } = useParams()
  const navigate = useScreenNavigate() // M12.1: a hidden Ask never pulls you back to it
  const [chats, setChats] = useState<ChatSummary[] | null>(null)
  const [turns, setTurns] = useState<Turn[]>([])
  const [shown, setShown] = useState<number | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [routeOpen, setRouteOpen] = useState(true)
  const nextId = useRef(1)
  const asking = useRef<number | null>(null) // the turn being answered now (Stop marks it)
  const controller = useRef<AbortController | null>(null)
  const openChat = useRef<string | null>(null) // the chat these turns belong to (null: a new one, not saved yet)
  const justSaved = useRef<string | null>(null) // a chat this page just created (the URL follows it; no reload)
  const end = useRef<HTMLDivElement>(null)
  const roleLabel = level === me.access_level ? me.role : `${me.role}, viewing as ${level}`

  const reloadChats = useCallback(() => {
    apiGet<{ chats: ChatSummary[] }>('/chats').then((r) => setChats(r.chats)).catch(() => setChats([]))
  }, [])
  useEffect(reloadChats, [reloadChats])

  // Open the chat the URL names, unless it is the one being written to right now
  useEffect(() => {
    const wanted = chatId ?? null
    if (wanted && wanted === justSaved.current) return // our own new chat: its turns are already on screen
    controller.current?.abort()
    setBusy(false)
    openChat.current = wanted
    setLoadError(null)
    if (!wanted) { setTurns([]); setShown(null); return }
    setTurns([])
    const abort = new AbortController()
    apiGet<{ messages: StoredMessage[] }>(`/chats/${wanted}`, abort.signal)
      .then((r) => {
        const restored = turnsFromChat(r.messages, me.role)
        setTurns(restored)
        setShown(restored.length ? restored[restored.length - 1].id : null)
      })
      .catch((e) => { if (!abort.signal.aborted) setLoadError(explain(e)) })
    return () => abort.abort()
  }, [chatId, me.role])

  const lastDone = Boolean(turns[turns.length - 1]?.answer)
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'end', behavior: 'smooth' }) }, [turns.length, lastDone])

  async function ask(question: string) {
    const id = nextId.current++
    asking.current = id
    setTurns((all) => [...all, { id, question, level, roleLabel, events: [] }])
    setShown(id)
    setBusy(true)
    controller.current?.abort()
    const abort = (controller.current = new AbortController())
    const update = (change: (t: Turn) => Turn) => setTurns((all) => all.map((t) => (t.id === id ? change(t) : t)))
    const onEvent = (e: TraceEvent) => {
      if (e.step === 'saved') {
        if (!e.saved) return update((t) => ({ ...t, saveFailed: true }))
        const chat = e.chat as ChatSummary
        update((t) => ({ ...t, messageId: Number(e.message_id), feedback: null }))
        if (openChat.current !== chat.id) {
          openChat.current = chat.id
          justSaved.current = chat.id
          navigate(`/c/${chat.id}`, { replace: !chatId })
        }
        reloadChats()
        return
      }
      update((t) => ({
        ...t,
        events: [...t.events, e],
        answer: e.step === 'answered' || e.step === 'declined' ? (e.answer as Answer) : t.answer,
      }))
    }
    try {
      await askStream({ question, access_level: level, chat_id: openChat.current }, onEvent, abort.signal)
    } catch (error) {
      if (abort.signal.aborted) update((t) => ({ ...t, stopped: true }))
      else update((t) => ({ ...t, error: explain(error) }))
    } finally {
      if (controller.current === abort) setBusy(false)
    }
  }

  function submit(event?: FormEvent) {
    event?.preventDefault()
    const q = text.trim()
    if (q.length < 3 || busy) return
    setText('')
    void ask(q)
  }

  function enterSends(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submit() }
  }

  function stop() {
    controller.current?.abort()
    setBusy(false)
    const id = asking.current
    setTurns((all) => all.map((t) => (t.id === id && !t.messageId && !t.error ? { ...t, stopped: true } : t)))
  }

  /** A failed or stopped question, asked again in the same place. */
  function retry(turn: Turn) {
    if (busy) return
    setTurns((all) => all.filter((t) => t.id !== turn.id))
    void ask(turn.question)
  }

  function newChat() {
    controller.current?.abort()
    openChat.current = null
    setTurns([])
    setShown(null)
    setBusy(false)
    setLoadError(null)
    if (chatId) navigate('/')
  }

  async function rename(id: string, title: string) {
    await apiSend('PATCH', `/chats/${id}`, { title })
    reloadChats()
  }

  async function remove(id: string) {
    await apiSend('DELETE', `/chats/${id}`)
    if (id === openChat.current) newChat()
    reloadChats()
  }

  async function rate(turn: Turn, value: number | null, comment?: string) {
    if (!turn.messageId) return
    setTurns((all) => all.map((t) => (t.id === turn.id ? { ...t, feedback: value } : t)))
    await apiSend('POST', `/messages/${turn.messageId}/feedback`, { value, comment: comment ?? null }).catch(() => {})
  }

  const shownTurn = turns.find((t) => t.id === shown) ?? null
  const route = useMemo(() => (shownTurn ? routeFromEvents(shownTurn.events, { roleLabel: shownTurn.roleLabel }) : null),
    [shownTurn])
  const title = chats?.find((c) => c.id === openChat.current)?.title

  return (
    <Frame>
      <div className={`ask-layout${routeOpen ? '' : ' route-closed'}`}>
        <ChatSidebar chats={chats} activeId={chatId ?? null} onNew={newChat} onRename={rename} onDelete={remove} />
        <main className="main chat" aria-label="Conversation">
          <div className="chat-head">
            <span className="chat-title">{title ?? (turns.length ? 'New chat' : '')}</span>
            {level !== me.access_level && <span className="tag">Viewing as {level}</span>}
            <button type="button" className="btn-outline small" onClick={() => setRouteOpen(!routeOpen)} aria-pressed={routeOpen}>
              {routeOpen ? 'Hide route' : 'Show route'}
            </button>
          </div>
          <div className="messages">
            {loadError ? (
              <div className="notice error" role="alert">{loadError}</div>
            ) : turns.length === 0 && chatId ? (
              <div className="notice">Opening the chat…</div>
            ) : turns.length === 0 ? (
              <section className="empty">
                <h1>New conversation</h1>
                <p className="muted">{intro?.about || 'Ask about the documents in the knowledge base.'} You see what
                  {' '}{/^[aeiou]/i.test(me.role) ? 'an' : 'a'} {me.role.toLowerCase()} may see ({level} documents and below). Follow-up questions keep the context of
                  this chat, and the chat is saved so you can come back to it.</p>
                {intro?.documents === 0 ? (
                  <div className="notice">The knowledge base is empty.{me.admin ? ' Add documents on the Knowledge tab.' : ' An administrator can add documents.'}</div>
                ) : introLoading ? (
                  <p className="muted small">Reading the documents to suggest questions…</p>
                ) : (
                  <div className="examples">
                    {(intro?.questions ?? []).map((q) => (
                      <button key={q} type="button" className="btn-outline" onClick={() => void ask(q)}>{q}</button>
                    ))}
                  </div>
                )}
              </section>
            ) : (
              turns.map((t, i) => (
                <TurnView key={t.id} turn={t} first={i === 0} shown={t.id === shown} onShow={() => setShown(t.id)}
                  onRate={(v, c) => void rate(t, v, c)} onSuggest={(q) => !busy && void ask(q)}
                  latest={i === turns.length - 1} onRetry={() => retry(t)} />
              ))
            )}
            <div ref={end} />
          </div>
          <form className="ask-form" onSubmit={submit}>
            <textarea aria-label="Question" placeholder="Ask a question or a follow-up (Enter sends, Shift+Enter: new line)"
              value={text} maxLength={1000} rows={1} onChange={(e) => setText(e.target.value)} onKeyDown={enterSends} />
            {busy
              ? <button type="button" className="btn-white" onClick={stop}>Stop</button>
              : <button type="submit" className="btn-lime" disabled={text.trim().length < 3}>Ask</button>}
          </form>
        </main>
        {routeOpen && <RoutePanel model={route} question={shownTurn?.question ?? null} />}
      </div>
    </Frame>
  )
}

type TurnProps = {
  turn: Turn
  first: boolean
  shown: boolean
  latest: boolean
  onShow: () => void
  onRate: (value: number | null, comment?: string) => void
  onSuggest: (question: string) => void
  onRetry: () => void
}

function TurnView({ turn, first, shown, latest, onShow, onRate, onSuggest, onRetry }: TurnProps) {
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
          <div className="answer-body">
            <strong className="red">The answer failed</strong><p>{turn.error}</p>
            {latest && <button type="button" className="btn-outline small" onClick={onRetry}>Retry</button>}
          </div>
          {routeButton}
        </section>
      ) : !a ? (
        turn.stopped ? (
          <section className="answer declined">
            <div className="answer-body"><p className="muted">Stopped. Nothing was saved.</p>
              {latest && <button type="button" className="btn-outline small" onClick={onRetry}>Ask again</button>}</div>
            {routeButton}
          </section>
        ) : (
          <section className="answer pending" aria-busy="true">
            <div className="answer-body">
              <p className="muted">Working it out… the route on the right fills in step by step.</p>
              <span className="skeleton" /><span className="skeleton short" />
            </div>
            {routeButton}
          </section>
        )
      ) : !a.found ? (
        <section className="answer declined">
          <svg width="28" height="28" viewBox="0 0 24 24" fill="none" className="tag-icon" aria-hidden="true">
            <path d="M20 12l-8 8-9-9V3h8l9 9z" /><circle cx="7.5" cy="7.5" r="1.5" />
          </svg>
          <div className="answer-body">
            <strong className="red">Not found in the documents you can access</strong>
            <p>{declineText(a)}</p>
            {a.related && a.related.length > 0 && <Related passages={a.related} level={turn.level} />}
          </div>
          {routeButton}
        </section>
      ) : (
        <section className={`answer${a.route === 'chat' ? ' general' : ''}`}>
          <div className="answer-body">
            {a.route === 'chat' && <p className="muted small">General reply, not from the documents</p>}
            {a.rewritten_question && a.route !== 'chat' && (
              <p className="muted small">Read with the conversation as: {a.rewritten_question}</p>
            )}
            <AnswerText answer={a} />
            <Sources answer={a} level={turn.level} />
          </div>
          <div className="answer-side">
            {routeButton}
            {first && a.route !== 'chat' && (
              <table className="record" aria-label="Answer record">
                <tbody>{recordRows(turn).map(([k, v]) => <tr key={k}><th scope="row">{k}</th><td>{v}</td></tr>)}</tbody>
              </table>
            )}
          </div>
        </section>
      )}
      {a && !turn.error && (
        <Actions turn={turn} onRate={onRate} />
      )}
      {latest && a && suggestionsOf(turn).length > 0 && (
        <div className="suggestions" aria-label="Suggested questions">
          {suggestionsOf(turn).map((q) => <button key={q} type="button" className="chip" onClick={() => onSuggest(q)}>{q}</button>)}
        </div>
      )}
    </article>
  )
}

function Actions({ turn, onRate }: { turn: Turn; onRate: (value: number | null, comment?: string) => void }) {
  const [copied, setCopied] = useState(false)
  const [asking, setAsking] = useState(false)
  const [comment, setComment] = useState('')
  const a = turn.answer as Answer
  const copy = async () => {
    try { await navigator.clipboard.writeText(copyText(a)); setCopied(true); setTimeout(() => setCopied(false), 1500) } catch { /* no clipboard */ }
  }
  const rate = (v: number) => {
    const next = turn.feedback === v ? null : v
    onRate(next)
    setAsking(next === -1)
  }
  return (
    <div className="turn-actions">
      <button type="button" className="icon-btn" onClick={() => void copy()} aria-label="Copy answer">{copied ? 'Copied' : 'Copy'}</button>
      {turn.messageId ? (
        <>
          <button type="button" className="icon-btn" aria-label="Helpful" aria-pressed={turn.feedback === 1} onClick={() => rate(1)}>👍</button>
          <button type="button" className="icon-btn" aria-label="Not helpful" aria-pressed={turn.feedback === -1} onClick={() => rate(-1)}>👎</button>
        </>
      ) : turn.stopped ? null : <span className="muted small">{turn.saveFailed ? 'Not saved' : 'Saving…'}</span>}
      {asking && (
        <form className="comment" onSubmit={(e) => { e.preventDefault(); onRate(-1, comment.trim()); setAsking(false) }}>
          <input aria-label="What was wrong?" placeholder="What was wrong? (optional, seen by the admin)" value={comment}
            maxLength={1000} onChange={(e) => setComment(e.target.value)} />
          <button type="submit" className="btn-outline small">Send</button>
        </form>
      )}
    </div>
  )
}

function Sources({ answer, level }: { answer: Answer; level: string }) {
  const cards = sourceCards(answer)
  if (!cards.length) return null
  return (
    <div className="sources" aria-label="Sources">
      {cards.map((c) => (
        <a key={c.source} className="source" href={fileUrl(c, level, API_BASE)} target="_blank" rel="noreferrer">
          <span className="cite">{c.n}</span>
          <span><span className="mono">{c.doc_no}</span> <span className="muted small">p. {c.page}</span><br /><span className="muted small">{c.title}</span></span>
        </a>
      ))}
    </div>
  )
}

/** Declined, but the documents do mention the topic: the closest passages, so the person can judge for themselves. */
function Related({ passages, level }: { passages: Citation[]; level: string }) {
  return (
    <div className="related" aria-label="Closest passages">
      <p className="small">The documents don't answer this directly. Closest passages:</p>
      {passages.map((c) => (
        <a key={`${c.source}-${c.page}`} className="passage" href={fileUrl(c, level, API_BASE)} target="_blank" rel="noreferrer">
          <span className="mono">{c.doc_no}{c.version ? ` Rev ${c.version}` : ''}</span> <span className="muted small">page {c.page}</span>
          <span className="snippet">“{c.snippet}”</span>
        </a>
      ))}
    </div>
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

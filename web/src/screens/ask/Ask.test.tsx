import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import type { StoredMessage } from '../../api/types'
import { parseRecordedStream } from '../../api/sse'
import declined from '../../test/fixtures/stream-declined.txt?raw'
import followUp from '../../test/fixtures/stream-follow-up.txt?raw'
import sql from '../../test/fixtures/stream-sql.txt?raw'
import { ENGINEER, renderAt } from '../../test/render'
import { Ask } from './Ask'

type Body = { question: string; access_level: string; chat_id?: string | null }
type Call = { method: string; path: string; body: unknown }

/**
 * A small fake of the API for the Ask screen: /ask/stream answers with a recorded stream and then a `saved` event
 * (like the real server), /chats lists what was saved, /chats/{id} returns it, PATCH/DELETE/feedback are recorded.
 */
function fakeServer(pick: (b: Body) => string | number | 'hang' = () => sql) {
  const calls: Call[] = []
  const chats: { id: string; title: string; created_at: string; updated_at: string }[] = []
  const messages: Record<string, StoredMessage[]> = {}
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = new URL(String(input), 'http://test').pathname.replace(/^\/api/, '')
    const method = init.method ?? 'GET'
    const body = init.body ? JSON.parse(String(init.body)) : null
    calls.push({ method, path, body })
    if (path === '/ask/stream') {
      const b = body as Body
      const hit = pick(b)
      if (typeof hit === 'number') return json({ detail: 'mocked' }, hit)
      if (hit === 'hang') {
        return new Response(new ReadableStream({
          start(c) { c.enqueue(new TextEncoder().encode('event: understood\ndata: {"step":"understood","elapsed_ms":0,"access_level":"confidential"}\n\n')) },
        }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
      }
      const events = parseRecordedStream(hit)
      const final = events.find((e) => e.step === 'answered' || e.step === 'declined')!
      let id = b.chat_id
      const isNew = !id
      if (!id) {
        id = `chat${chats.length + 1}`
        const now = new Date().toISOString()
        chats.unshift({ id, title: b.question, created_at: now, updated_at: now })
        messages[id] = []
      }
      const message = { id: 100 + calls.length, question: b.question, answer: final.answer, events, access_level: b.access_level,
        feedback: null, comment: null, created_at: new Date().toISOString() } as StoredMessage
      messages[id].push(message)
      const saved = { step: 'saved', saved: true, chat: chats.find((c) => c.id === id), message_id: message.id, new_chat: isNew }
      return new Response(`${hit}\n\nevent: saved\ndata: ${JSON.stringify(saved)}\n\n`, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
    }
    if (path === '/chats' && method === 'GET') return json({ chats })
    const chat = path.match(/^\/chats\/(\w+)$/)
    if (chat && method === 'GET') return messages[chat[1]] ? json({ chat: chats.find((c) => c.id === chat[1]), messages: messages[chat[1]] }) : json({ detail: 'No such chat' }, 404)
    if (chat && method === 'PATCH') { chats.find((c) => c.id === chat[1])!.title = (body as { title: string }).title; return json({}) }
    if (chat && method === 'DELETE') { chats.splice(chats.findIndex((c) => c.id === chat[1]), 1); return json({}) }
    if (path.startsWith('/messages/')) return json({})
    return json({ detail: `no mock for ${method} ${path}` }, 404)
  }))
  return { calls, chats, messages, asked: () => calls.filter((c) => c.path === '/ask/stream').map((c) => c.body as Body) }
}

async function askQ(text: string) {
  await userEvent.type(screen.getByLabelText('Question'), text)
  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
}

const Q = 'Which supplier contracts have no warranty clause?'

function renderAsk(path = '/', me = undefined as Parameters<typeof renderAt>[2]) {
  return renderAt(<Routes><Route path="/" element={<Ask />} /><Route path="/c/:chatId" element={<Ask />} /></Routes>, path, me)
}

describe('Ask', () => {
  it('starts empty with the example questions and an empty chat list', async () => {
    fakeServer()
    renderAsk()
    expect(screen.getByRole('heading', { name: 'New conversation' })).toBeInTheDocument()
    expect(await screen.findByText(/Your chats are saved here/)).toBeInTheDocument()
    expect(screen.getByText(/Waiting for a question/)).toBeInTheDocument()
  })

  it('answers with numbered citations, a record, sources and the route', async () => {
    fakeServer()
    renderAsk()
    await askQ(Q)
    expect(await screen.findByRole('table', { name: 'Answer record' })).toHaveTextContent('Contracts table')
    expect(screen.getAllByLabelText('source 1').length).toBeGreaterThan(0)
    const sources = screen.getByLabelText('Sources')
    expect(within(sources).getByRole('link', { name: /CTR-2026-003/ })).toHaveAttribute('href',
      '/api/documents/CTR-2026-003.pdf/file?access_level=confidential#page=1')
    const route = screen.getByRole('complementary', { name: 'How this was answered' })
    expect(within(route).getByText('Found 2 contracts')).toBeInTheDocument()
    expect(within(route).getByText(/^Answer in/)).toBeInTheDocument()
  })

  it('the first answer is saved: the chat appears in the sidebar and can be rated', async () => {
    const server = fakeServer()
    renderAsk()
    await askQ(Q)
    const sidebar = screen.getByRole('complementary', { name: 'Your chats' })
    expect(await within(sidebar).findByRole('link', { name: Q })).toHaveAttribute('href', '/c/chat1')
    await userEvent.click(await screen.findByRole('button', { name: 'Not helpful' }))
    await userEvent.type(screen.getByLabelText('What was wrong?'), 'missing the end date')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    const rated = server.calls.filter((c) => c.path.startsWith('/messages/'))
    expect(rated.map((c) => c.body)).toEqual([{ value: -1, comment: null }, { value: -1, comment: 'missing the end date' }])
  })

  it('a follow-up continues the saved chat: the server reads the history, the page sends only the chat id', async () => {
    const server = fakeServer((b) => (b.chat_id ? followUp : sql))
    renderAsk()
    await askQ(Q)
    await screen.findByRole('button', { name: 'Helpful' }) // saved
    await askQ('When does the Lakeside one end?')
    expect(await screen.findByText(/Read with the conversation as:/)).toBeInTheDocument()
    expect(server.asked().map((b) => b.chat_id ?? null)).toEqual([null, 'chat1'])
    expect(server.asked()[1]).not.toHaveProperty('history')
  })

  it('opening /c/<id> brings the chat back with its answer and route', async () => {
    const server = fakeServer()
    const events = parseRecordedStream(sql)
    server.chats.push({ id: 'old1', title: 'Old chat', created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z' })
    server.messages.old1 = [{ id: 7, question: Q, answer: events.find((e) => e.step === 'answered')!.answer, events,
      access_level: 'confidential', feedback: 1, comment: null, created_at: '2026-01-01T00:00:00Z' } as StoredMessage]
    renderAsk('/c/old1')
    expect(await screen.findByRole('table', { name: 'Answer record' })).toHaveTextContent('Contracts table')
    expect(screen.getByRole('button', { name: 'Helpful' })).toHaveAttribute('aria-pressed', 'true')
    const route = screen.getByRole('complementary', { name: 'How this was answered' })
    expect(within(route).getByText('Found 2 contracts')).toBeInTheDocument()
    expect(within(screen.getByRole('complementary', { name: 'Your chats' })).getByRole('link', { name: 'Old chat' }))
      .toHaveAttribute('aria-current', 'page')
  })

  it('New chat clears the conversation, so the next question starts another chat', async () => {
    const server = fakeServer()
    renderAsk()
    await askQ(Q)
    await screen.findByRole('button', { name: 'Helpful' })
    await userEvent.click(screen.getByRole('button', { name: '+ New chat' }))
    expect(await screen.findByRole('heading', { name: 'New conversation' })).toBeInTheDocument()
    await askQ(Q)
    await waitFor(() => expect(server.asked()).toHaveLength(2))
    expect(server.asked()[1].chat_id ?? null).toBeNull()
  })

  it('Stop ends a slow answer, and nothing is saved', async () => {
    fakeServer(() => 'hang')
    renderAsk()
    await askQ(Q)
    await userEvent.click(await screen.findByRole('button', { name: 'Stop' }))
    expect(await screen.findByText('Stopped. Nothing was saved.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeInTheDocument()
  })

  it('a failed answer offers Retry, which asks the same question again', async () => {
    let first = true
    const server = fakeServer(() => { if (first) { first = false; return 500 } return sql })
    renderAsk()
    await askQ(Q)
    expect(await screen.findByText('The answer failed')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByRole('button', { name: 'Helpful' })).toBeInTheDocument()
    expect(screen.queryByText('The answer failed')).not.toBeInTheDocument()
    expect(server.asked().map((b) => b.question)).toEqual([Q, Q])
  })

  it('rename and delete a chat from the sidebar, with a confirmation before deleting', async () => {
    const server = fakeServer()
    renderAsk()
    await askQ(Q)
    const sidebar = screen.getByRole('complementary', { name: 'Your chats' })
    await within(sidebar).findByRole('link', { name: Q })
    await userEvent.click(within(sidebar).getByRole('button', { name: `Options for ${Q}` }))
    await userEvent.click(within(sidebar).getByRole('menuitem', { name: 'Rename' }))
    const name = within(sidebar).getByLabelText('Chat name')
    await userEvent.clear(name)
    await userEvent.type(name, 'Warranty gaps{Enter}')
    expect(await within(sidebar).findByRole('link', { name: 'Warranty gaps' })).toBeInTheDocument()
    await userEvent.click(within(sidebar).getByRole('button', { name: 'Options for Warranty gaps' }))
    await userEvent.click(within(sidebar).getByRole('menuitem', { name: 'Delete' }))
    await userEvent.click(within(sidebar).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(within(sidebar).queryByRole('link', { name: 'Warranty gaps' })).not.toBeInTheDocument())
    expect(server.calls.map((c) => `${c.method} ${c.path}`)).toEqual(expect.arrayContaining(['PATCH /chats/chat1', 'DELETE /chats/chat1']))
    expect(screen.getByRole('heading', { name: 'New conversation' })).toBeInTheDocument() // the open chat went with it
  })

  it('a decline explains itself; the level is the signed-in role, never chosen on the page', async () => {
    const server = fakeServer(() => declined)
    renderAsk('/', ENGINEER)
    expect(screen.getByText(/You see what a quality engineer may see \(internal documents and below\)/)).toBeInTheDocument()
    await askQ('What is the warranty in the Nordseal contract?')
    expect(await screen.findByText('Not found in the documents you can access')).toBeInTheDocument()
    expect(server.asked()[0].access_level).toBe('internal')
  })

  it('"Show the query" reveals the SQL the route wrote', async () => {
    fakeServer()
    renderAsk()
    await askQ(Q)
    await userEvent.click(await screen.findByRole('button', { name: 'Show the query' }))
    expect(screen.getByText(/FROM contracts/)).toBeInTheDocument()
  })

  it('an API error shows a plain message', async () => {
    fakeServer(() => 500)
    renderAsk()
    await askQ(Q)
    expect(await screen.findByRole('alert')).toHaveTextContent(/The answer failed/)
  })
})

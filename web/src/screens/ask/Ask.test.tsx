import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import followUp from '../../test/fixtures/stream-follow-up.txt?raw'
import sql from '../../test/fixtures/stream-sql.txt?raw'
import sqlInternal from '../../test/fixtures/stream-sql-internal.txt?raw'
import { renderAt } from '../../test/render'
import { Ask } from './Ask'

type Body = { question: string; access_level: string; history: { question: string; answer: string }[] }

/** fetch → /ask/stream answers with a recorded stream picked by the request; every request body is kept. */
function mockStream(pick: (b: Body) => string | number) {
  const bodies: Body[] = []
  vi.stubGlobal('fetch', vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body)) as Body
    bodies.push(body)
    const hit = pick(body)
    if (typeof hit === 'number') return new Response(JSON.stringify({ detail: 'mocked' }), { status: hit })
    return new Response(hit, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  }))
  return bodies
}

async function askQ(text: string) {
  await userEvent.type(screen.getByLabelText('Question'), text)
  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
}

describe('Ask', () => {
  it('starts empty with the example questions, as the default role', () => {
    renderAt(<Ask />)
    expect(screen.getByRole('heading', { name: 'New conversation' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Procurement manager' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/Waiting for a question/)).toBeInTheDocument()
  })

  it('answers with numbered citations, a record, sources and the route', async () => {
    mockStream(() => sql)
    renderAt(<Ask />)
    await askQ('Which supplier contracts have no warranty clause?')
    expect(await screen.findByRole('table', { name: 'Answer record' })).toHaveTextContent('Contracts table')
    expect(screen.getAllByLabelText('source 1').length).toBeGreaterThan(0)
    const sources = screen.getByRole('region', { name: 'Sources' })
    expect(within(sources).getByRole('link', { name: /CTR-2026-003/ })).toHaveAttribute('href',
      '/api/documents/CTR-2026-003.pdf/file?access_level=confidential#page=1')
    const route = screen.getByRole('complementary', { name: 'How this was answered' })
    expect(within(route).getByText('Found 2 contracts')).toBeInTheDocument()
    expect(within(route).getByText(/^Answer in/)).toBeInTheDocument()
  })

  it('"Show the query" reveals the SQL the route wrote', async () => {
    mockStream(() => sql)
    renderAt(<Ask />)
    await askQ('Which supplier contracts have no warranty clause?')
    await userEvent.click(await screen.findByRole('button', { name: 'Show the query' }))
    expect(screen.getByText(/FROM contracts/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Hide the query' }))
    expect(screen.queryByText(/FROM contracts/)).not.toBeInTheDocument()
  })

  it('a follow-up sends the conversation and shows how it was read', async () => {
    const bodies = mockStream((b) => (b.history.length ? followUp : sql))
    renderAt(<Ask />)
    await askQ('Which supplier contracts have no warranty clause?')
    await screen.findByRole('table', { name: 'Answer record' })
    await askQ('When does the Lakeside one end?')
    expect(await screen.findByText(/Read with the conversation as:/)).toBeInTheDocument()
    expect(bodies[1].history).toHaveLength(1)
    expect(bodies[1].history[0].question).toBe('Which supplier contracts have no warranty clause?')
  })

  it('switching role asks the latest question again at the new level: the answer changes', async () => {
    const bodies = mockStream((b) => (b.access_level === 'internal' ? sqlInternal : sql))
    renderAt(<Ask />)
    await askQ('Which supplier contracts have no warranty clause?')
    await screen.findByRole('table', { name: 'Answer record' })
    await userEvent.click(screen.getByRole('button', { name: 'Quality engineer' }))
    expect(await screen.findByText('Not found in the documents you can access')).toBeInTheDocument()
    expect(bodies.map((b) => b.access_level)).toEqual(['confidential', 'internal'])
    expect(bodies[1].question).toBe(bodies[0].question)
    expect(screen.getAllByRole('article')).toHaveLength(1) // replaced, not added
    const route = screen.getByRole('complementary', { name: 'How this was answered' })
    expect(within(route).getByText('Declined: not found')).toBeInTheDocument()
  })

  it('New chat clears the conversation, so the next question is sent without history', async () => {
    const bodies = mockStream(() => sql)
    renderAt(<Ask />)
    await askQ('Which supplier contracts have no warranty clause?')
    await screen.findByRole('table', { name: 'Answer record' })
    await userEvent.click(screen.getByRole('button', { name: 'New chat' }))
    expect(screen.getByRole('heading', { name: 'New conversation' })).toBeInTheDocument()
    await askQ('Which supplier contracts have no warranty clause?')
    await screen.findByRole('table', { name: 'Answer record' })
    expect(bodies[1].history).toEqual([])
  })

  it('an API error shows a plain message', async () => {
    mockStream(() => 401)
    renderAt(<Ask />)
    await askQ('Which supplier contracts have no warranty clause?')
    expect(await screen.findByRole('alert')).toHaveTextContent(/refused the key/)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()) // empty input again
  })
})

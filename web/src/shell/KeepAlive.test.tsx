import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { Link, MemoryRouter, Route } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { KeepAlive, tabOf, useTabPaths } from './KeepAlive'

function Nav() {
  const paths = useTabPaths()
  return (
    <nav>
      <Link to={paths.ask ?? '/'}>Ask</Link>
      <Link to={paths.knowledge ?? '/knowledge'}>Knowledge</Link>
    </nav>
  )
}

function Counter({ name }: { name: string }) {
  const [n, setN] = useState(0)
  return <><Nav /><button type="button" onClick={() => setN(n + 1)}>{name} {n}</button></>
}

describe('KeepAlive (M12.1)', () => {
  it('maps addresses to tabs', () => {
    expect(['/', '/c/abc', '/knowledge', '/admin', '/nope'].map(tabOf)).toEqual(['ask', 'ask', 'knowledge', 'admin', 'other'])
  })

  it('a tab keeps its state and its address while another tab is open', async () => {
    render(
      <MemoryRouter initialEntries={['/c/abc']}>
        <KeepAlive>
          <Route path="/" element={<Counter name="ask" />} />
          <Route path="/c/:chatId" element={<Counter name="chat" />} />
          <Route path="/knowledge" element={<Counter name="knowledge" />} />
        </KeepAlive>
      </MemoryRouter>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'chat 0' }))
    await userEvent.click(screen.getByRole('link', { name: 'Knowledge' }))
    await userEvent.click(screen.getByRole('button', { name: 'knowledge 0' }))
    expect(screen.queryByRole('button', { name: /chat/ })).not.toBeInTheDocument() // hidden, not gone
    expect(screen.getByRole('link', { name: 'Ask' })).toHaveAttribute('href', '/c/abc') // back to the open chat
    await userEvent.click(screen.getByRole('link', { name: 'Ask' }))
    expect(screen.getByRole('button', { name: 'chat 1' })).toBeInTheDocument() // the count survived
    await userEvent.click(screen.getByRole('link', { name: 'Knowledge' }))
    expect(screen.getByRole('button', { name: 'knowledge 1' })).toBeInTheDocument()
  })
})

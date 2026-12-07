import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { SIGNED_OUT_EVENT } from '../api/client'
import { Admin } from '../screens/admin/Admin'
import { Frame } from '../shell/Frame'
import { ADMIN, ENGINEER, mockApi, renderAt } from '../test/render'
import { AuthProvider, useAuth } from './auth'

function Shown() {
  const { me, level } = useAuth()
  return <p>Signed in: {me.display_name} at {level}</p>
}

const app = () => render(<MemoryRouter><AuthProvider><Shown /></AuthProvider></MemoryRouter>)

describe('sign in', () => {
  it('shows the sign-in page until the API knows who you are, then the app', async () => {
    const fetch = mockApi({
      '/auth/me': 401,
      '/auth/info': { brand: 'SoftNeurons', site: 'Kestrel Thermal, Plant 2' },
      'POST /auth/login': ENGINEER,
    })
    app()
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(await screen.findByText('SoftNeurons')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Username'), 'quality')
    await userEvent.type(screen.getByLabelText('Password'), 'correct-horse-1')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Signed in: Quinn at internal')).toBeInTheDocument()
    const login = fetch.mock.calls.find(([url]) => String(url).endsWith('/auth/login'))!
    expect(JSON.parse(String(login[1]?.body))).toEqual({ username: 'quality', password: 'correct-horse-1' })
  })

  it('a wrong password says so and empties the password box', async () => {
    mockApi({ '/auth/me': 401, '/auth/info': { brand: 'B', site: '' }, 'POST /auth/login': 401 })
    app()
    await userEvent.type(await screen.findByLabelText('Username'), 'quality')
    await userEvent.type(screen.getByLabelText('Password'), 'nope')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('mocked error')
    expect(screen.getByLabelText('Password')).toHaveValue('')
  })

  it('any 401 later (session ended) brings the sign-in page back', async () => {
    mockApi({ '/auth/me': ADMIN, '/auth/info': { brand: 'B', site: '' } })
    app()
    expect(await screen.findByText(/Signed in: Bo/)).toBeInTheDocument()
    act(() => { window.dispatchEvent(new Event(SIGNED_OUT_EVENT)) })
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })
})

describe('the header', () => {
  it('shows who is signed in; admins get the Admin tab and "View as"', async () => {
    renderAt(<Frame><Shown /></Frame>)
    expect(screen.getByRole('link', { name: 'Admin' })).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('View as'), 'internal')
    expect(screen.getByText('Signed in: Bo at internal')).toBeInTheDocument()
  })
})

describe('Admin: people', () => {
  it('lists people with their role and adds a person', async () => {
    const users = [
      { id: 1, username: 'boss', display_name: 'Bo', role: 'Administrator', disabled: false, created_at: '' },
      { id: 2, username: 'quality', display_name: 'Quinn', role: 'Quality engineer', disabled: false, created_at: '' },
    ]
    const roles = [{ label: 'Quality engineer', access_level: 'internal' }, { label: 'Administrator', access_level: 'confidential' }]
    const fetch = mockApi({ 'GET /admin/users': { users, roles }, 'POST /admin/users': { id: 3 }, 'PATCH /admin/users/2': {} })
    renderAt(<Admin />, '/admin')
    const table = await screen.findByRole('table')
    expect(within(table).getByLabelText('Role of quality')).toHaveValue('Quality engineer')
    expect(within(table).getByLabelText('Role of boss')).toBeDisabled() // not your own role
    await userEvent.click(within(table).getAllByRole('button', { name: 'Disable' })[0])
    const form = screen.getByRole('form', { name: 'Add a person' })
    await userEvent.type(within(form).getByLabelText('Username'), 'ana')
    await userEvent.type(within(form).getByLabelText('Password'), 'a-long-password')
    await userEvent.click(within(form).getByRole('button', { name: 'Add' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Added ana')
    const sent = fetch.mock.calls.filter(([, init]) => init?.method === 'POST' || init?.method === 'PATCH')
      .map(([url, init]) => [String(url), JSON.parse(String(init?.body))])
    expect(sent).toEqual([
      ['/api/admin/users/2', { disabled: true }],
      ['/api/admin/users', { username: 'ana', display_name: '', role: 'Quality engineer', password: 'a-long-password' }],
    ])
  })
})

describe('engineer header', () => {
  it('has no Admin tab and no View as', async () => {
    renderAt(<Frame><span>page</span></Frame>, '/', ENGINEER)
    await waitFor(() => expect(screen.getByText('page')).toBeInTheDocument())
    expect(screen.queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('View as')).not.toBeInTheDocument()
  })
})

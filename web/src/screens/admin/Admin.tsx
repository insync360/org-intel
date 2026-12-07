import { useState, type FormEvent } from 'react'
import { apiSend, explain } from '../../api/client'
import type { Role } from '../../api/types'
import { useApi } from '../../api/useApi'
import { useAuth } from '../../auth/auth'
import { Frame } from '../../shell/Frame'
import { Feedback } from './Feedback'

export type AppUser = { id: number; username: string; display_name: string; role: string; disabled: boolean; created_at: string }

/** Admin: who can sign in and with which role, and what people thought of the answers. */
export function Admin() {
  const [tab, setTab] = useState<'people' | 'feedback' | 'unanswered'>('people')
  return (
    <Frame>
      <main className="main">
        <div className="title">
          <h1>Admin</h1>
          <p>People and their roles decide what each person may see. Feedback and unanswered questions show where the
            documents fall short. Documents themselves are managed on the Knowledge page.</p>
        </div>
        <div className="subtabs" role="tablist" aria-label="Admin views">
          <button role="tab" type="button" aria-selected={tab === 'people'} onClick={() => setTab('people')}>People</button>
          <button role="tab" type="button" aria-selected={tab === 'feedback'} onClick={() => setTab('feedback')}>Rated not helpful</button>
          <button role="tab" type="button" aria-selected={tab === 'unanswered'} onClick={() => setTab('unanswered')}>Unanswered questions</button>
        </div>
        {tab === 'people' ? <People /> : <Feedback kind={tab === 'feedback' ? 'down' : 'unanswered'} />}
      </main>
    </Frame>
  )
}

function People() {
  const { me } = useAuth()
  const [version, setVersion] = useState(0)
  const list = useApi<{ users: AppUser[]; roles: Role[] }>(`/admin/users?v=${version}`)
  const [problem, setProblem] = useState<string | null>(null)
  const reload = () => setVersion((v) => v + 1)

  async function change(user: AppUser, body: Partial<{ role: string; disabled: boolean; password: string }>) {
    setProblem(null)
    try {
      await apiSend('PATCH', `/admin/users/${user.id}`, body)
      reload()
    } catch (error) {
      setProblem(`${user.username}: ${explain(error).replace(/^\d+: /, '')}`)
    }
  }


  if (list.error) return <div className="notice error" role="alert">{explain(list.error)}</div>
  if (!list.data) return <div className="notice">Loading people…</div>
  const roles = list.data.roles
  return (
    <section className="section" aria-label="People">
      {problem && <p className="red small" role="alert">{problem}</p>}
      <div className="scroll">
        <table className="table">
          <thead><tr><th>Username</th><th>Name</th><th>Role</th><th>Sees</th><th>Status</th><th /></tr></thead>
          <tbody>
            {list.data.users.map((u) => {
              const self = u.id === findSelf(list.data!.users, me.username)
              return (
                <tr key={u.id} className={u.disabled ? 'superseded' : undefined}>
                  <td className="mono">{u.username}</td>
                  <td>{u.display_name}</td>
                  <td>
                    <select aria-label={`Role of ${u.username}`} value={u.role} disabled={self}
                      onChange={(e) => void change(u, { role: e.target.value })}>
                      {roles.map((r) => <option key={r.label} value={r.label}>{r.label}</option>)}
                    </select>
                  </td>
                  <td>{roles.find((r) => r.label === u.role)?.access_level ?? '–'}</td>
                  <td className={u.disabled ? 'red' : undefined}>{u.disabled ? 'Disabled' : 'Active'}</td>
                  <td className="actions">
                    <ResetPassword user={u} onSet={(password) => change(u, { password })} />
                    {!self && (
                      <button type="button" className="btn-outline small" onClick={() => void change(u, { disabled: !u.disabled })}>
                        {u.disabled ? 'Enable' : 'Disable'}
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <AddPerson roles={roles} onAdded={reload} />
    </section>
  )
}

/** An inline box instead of a browser prompt: type the new password, Set. Tell the person yourself. */
function ResetPassword({ user, onSet }: { user: AppUser; onSet: (password: string) => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [password, setPassword] = useState('')
  if (!open) return <button type="button" className="btn-outline small" onClick={() => setOpen(true)}>Reset password</button>
  return (
    <form className="inline-form" onSubmit={(e) => { e.preventDefault(); void onSet(password).then(() => { setOpen(false); setPassword('') }) }}>
      <input type="password" autoComplete="new-password" aria-label={`New password for ${user.username}`} value={password}
        placeholder="New password" onChange={(e) => setPassword(e.target.value)} autoFocus />
      <button type="submit" className="btn-outline small" disabled={!password}>Set</button>
      <button type="button" className="link small" onClick={() => setOpen(false)}>Cancel</button>
    </form>
  )
}

const findSelf = (users: AppUser[], username: string) => users.find((u) => u.username === username)?.id

function AddPerson({ roles, onAdded }: { roles: Role[]; onAdded: () => void }) {
  const empty = { username: '', display_name: '', role: roles[0]?.label ?? '', password: '' }
  const [form, setForm] = useState(empty)
  const [problem, setProblem] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setProblem(null)
    setDone(null)
    try {
      await apiSend('POST', '/admin/users', form)
      setDone(`Added ${form.username}. Give them the password yourself; it is not shown again.`)
      setForm(empty)
      onAdded()
    } catch (error) {
      setProblem(explain(error).replace(/^\d+: /, ''))
    }
  }

  return (
    <form className="card-form inline" onSubmit={submit} aria-label="Add a person">
      <h2>Add a person</h2>
      <label>Username<input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} /></label>
      <label>Name<input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></label>
      <label>Role
        <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
          {roles.map((r) => <option key={r.label} value={r.label}>{r.label} ({r.access_level})</option>)}
        </select>
      </label>
      <label>Password<input type="password" autoComplete="new-password" value={form.password}
        onChange={(e) => setForm({ ...form, password: e.target.value })} /></label>
      <button type="submit" className="btn-lime" disabled={!form.username || !form.password}>Add</button>
      {problem && <p className="red small" role="alert">{problem}</p>}
      {done && <p className="lime small" role="status">{done}</p>}
    </form>
  )
}

import { useState, type FormEvent } from 'react'
import { apiPost, explain } from '../api/client'
import { useAuth } from '../auth/auth'
import { Frame } from '../shell/Frame'

/** Change your own password. Every session (this one too) ends, so you sign in again with the new one. */
export function Account() {
  const { me } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (next !== again) return setProblem('The two new passwords differ.')
    setBusy(true)
    setProblem(null)
    try {
      await apiPost('/auth/password', { current, new: next })
      window.location.assign('/') // the session ended: the sign-in page comes up
    } catch (error) {
      setProblem(explain(error).replace(/^\d+: /, ''))
      setBusy(false)
    }
  }

  return (
    <Frame>
      <main className="main narrow">
        <div className="title">
          <h1>Your account</h1>
          <p><span className="mono">{me.username}</span> · {me.display_name} · {me.role} (sees {me.access_level} documents and below).
            Only an administrator can change your role.</p>
        </div>
        <form className="card-form" onSubmit={submit} aria-label="Change password">
          <h2>Change password</h2>
          <label>Current password<input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></label>
          <label>New password<input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} /></label>
          <label>New password again<input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} /></label>
          {problem && <p className="red small" role="alert">{problem}</p>}
          <p className="small muted">You will be signed out everywhere and sign in again with the new password.</p>
          <button className="btn-lime" type="submit" disabled={busy || !current || !next || !again}>Change password</button>
        </form>
      </main>
    </Frame>
  )
}

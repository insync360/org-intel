import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, apiGet, apiPost, explain } from '../api/client'
import type { Me } from './auth'

type Info = { brand: string; site: string }

/** The sign-in page: username and password. The server sets an HttpOnly cookie; the page never sees a token. */
export function SignIn({ onSignedIn }: { onSignedIn: (me: Me) => void }) {
  const [info, setInfo] = useState<Info | null>(null)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    apiGet<Info>('/auth/info').then(setInfo).catch(() => setInfo(null))
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!username.trim() || !password || busy) return
    setBusy(true)
    setProblem(null)
    try {
      onSignedIn(await apiPost<Me>('/auth/login', { username: username.trim(), password }))
    } catch (error) {
      setPassword('')
      setProblem(error instanceof ApiError && (error.status === 401 || error.status === 429) ? error.message : explain(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <div className="frame signin-frame">
        <main className="signin">
          <div className="brand">
            <b>{info?.brand ?? 'Knowledge base'}</b>
            {info?.site && <span>{info.site}</span>}
          </div>
          <h1>Sign in</h1>
          <p className="muted">Answers come only from the documents your role may see. Ask your administrator for an
            account.</p>
          <form onSubmit={submit} className="signin-form">
            <label>Username
              <input autoComplete="username" autoFocus value={username} onChange={(e) => setUsername(e.target.value)} />
            </label>
            <label>Password
              <input type="password" autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} />
            </label>
            {problem && <p className="red small" role="alert">{problem}</p>}
            <button type="submit" className="btn-lime" disabled={busy || !username.trim() || !password}>
              {busy ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
        </main>
      </div>
    </div>
  )
}

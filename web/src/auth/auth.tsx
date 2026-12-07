import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { ApiError, apiGet, apiPost, explain, SIGNED_OUT_EVENT } from '../api/client'
import { SignIn } from './SignIn'

/** Who is signed in (GET /auth/me). The server decides the level from the role; the page only displays it. */
export type Me = {
  username: string
  display_name: string
  role: string
  access_level: string
  admin: boolean
  view_levels: string[] // admins may "view as" any of these (their level and below)
}

type AuthState = {
  me: Me
  /** The level the pages ask at: the user's own, or a lower one an admin picked in "View as". */
  level: string
  setViewAs: (level: string) => void
  signOut: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)

/** Shows the sign-in page until someone is signed in, then the app. Any 401 later brings the sign-in page back. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined) // undefined: still checking
  const [error, setError] = useState<string | null>(null)
  const [viewAs, setViewAs] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    apiGet<Me>('/auth/me')
      .then((m) => live && setMe(m))
      .catch((e) => {
        if (!live) return
        if (e instanceof ApiError && e.status === 401) setMe(null)
        else setError(explain(e))
      })
    const signedOut = () => { setMe(null); setViewAs(null) }
    window.addEventListener(SIGNED_OUT_EVENT, signedOut)
    return () => { live = false; window.removeEventListener(SIGNED_OUT_EVENT, signedOut) }
  }, [])

  const signOut = useCallback(async () => {
    try { await apiPost('/auth/logout', {}) } finally { setMe(null); setViewAs(null) }
  }, [])

  if (error) return <div className="page"><div className="notice error" role="alert">{error}</div></div>
  if (me === undefined) return <div className="page"><div className="notice">Loading…</div></div>
  if (me === null) return <SignIn onSignedIn={(m) => { setError(null); setMe(m) }} />
  const level = viewAs && me.view_levels.includes(viewAs) ? viewAs : me.access_level
  return <AuthContext.Provider value={{ me, level, setViewAs, signOut }}>{children}</AuthContext.Provider>
}

/** For tests: a signed-in user without calling the API. */
export function StaticAuth({ me, level, children }: { me: Me; level?: string; children: ReactNode }) {
  const [viewAs, setViewAs] = useState(level ?? me.access_level)
  return (
    <AuthContext.Provider value={{ me, level: viewAs, setViewAs, signOut: async () => {} }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth(): AuthState {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth outside AuthProvider')
  return auth
}

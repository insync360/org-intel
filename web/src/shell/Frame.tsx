import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/auth'
import { useConfig } from '../config'
import { useIntro } from '../intro'
import { tabOf, useTabPaths } from './KeepAlive'

export const TABS = [
  { to: '/', label: 'Ask' },
  { to: '/knowledge', label: 'Knowledge' },
  { to: '/proof', label: 'Proof' },
  { to: '/how', label: 'How it works' },
]
const ADMIN_TAB = { to: '/admin', label: 'Admin' }

/** The design's outer frame: lime outline with a soft glow, the A–F zone strip, and the header with tabs. */
export function Frame({ headerRight, children }: { headerRight?: ReactNode; children: ReactNode }) {
  const config = useConfig()
  const { me } = useAuth()
  const { intro } = useIntro() // M12.1: the subtitle describes the documents actually in the knowledge base
  const subtitle = intro ? (intro.documents === 0 ? 'No documents yet' : intro.site) : ''
  const tabs = me.admin ? [...TABS, ADMIN_TAB] : TABS
  const here = tabOf(useLocation().pathname)
  const remembered = useTabPaths() // M12.1: a tab link goes back to where you were on that tab
  return (
    <div className="page">
      <div className="frame">
        <div className="zones" aria-hidden="true">
          {['A', 'B', 'C', 'D', 'E', 'F'].map((z) => <span key={z}>{z}</span>)}
        </div>
        <header className="header">
          <div className="brand">
            <b>{config.brand}</b>
            {subtitle && <span>{subtitle}</span>}
          </div>
          <nav className="tabs" aria-label="Sheets">
            {tabs.map((t) => {
              const tab = tabOf(t.to)
              const active = tab === here
              return (
                <Link key={t.to} to={remembered[tab] ?? t.to} className={active ? 'active' : ''} aria-current={active ? 'page' : undefined}>
                  {t.label}
                </Link>
              )
            })}
          </nav>
          <div className="header-right">
            {headerRight}
            <UserMenu />
          </div>
        </header>
        {children}
      </div>
    </div>
  )
}

/** Who is signed in, their role, "View as" for admins, and the way out. */
function UserMenu() {
  const { me, level, setViewAs, signOut } = useAuth()
  const viewing = level !== me.access_level
  return (
    <details className="user-menu">
      <summary aria-label="Account">
        <span className="avatar" aria-hidden="true">{me.display_name.slice(0, 1).toUpperCase()}</span>
        <span className="user-text"><b>{me.display_name}</b><span>{viewing ? `Viewing as ${level}` : me.role}</span></span>
      </summary>
      <div className="menu" role="menu">
        <p className="small muted">Signed in as <span className="mono">{me.username}</span><br />{me.role}, sees {me.access_level} documents</p>
        {me.admin && (
          <label className="small">View as{' '}
            <select value={level} onChange={(e) => setViewAs(e.target.value)} aria-label="View as">
              {me.view_levels.map((l) => <option key={l} value={l}>{l}{l === me.access_level ? ' (you)' : ''}</option>)}
            </select>
          </label>
        )}
        <Link to="/account" role="menuitem">Change password</Link>
        <button type="button" role="menuitem" className="link" onClick={() => void signOut()}>Sign out</button>
      </div>
    </details>
  )
}

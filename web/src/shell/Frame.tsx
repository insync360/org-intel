import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { useConfig } from '../config'

export const TABS = [
  { to: '/', label: 'Ask' },
  { to: '/knowledge', label: 'Knowledge' },
  { to: '/proof', label: 'Proof' },
  { to: '/how', label: 'How it works' },
]

/** The design's outer frame: lime outline with a soft glow, the A–F zone strip, and the header with tabs. */
export function Frame({ headerRight, children }: { headerRight?: ReactNode; children: ReactNode }) {
  const config = useConfig()
  return (
    <div className="page">
      <div className="frame">
        <div className="zones" aria-hidden="true">
          {['A', 'B', 'C', 'D', 'E', 'F'].map((z) => <span key={z}>{z}</span>)}
        </div>
        <header className="header">
          <div className="brand">
            <b>{config.brand}</b>
            {config.site && <span>{config.site}</span>}
          </div>
          <nav className="tabs" aria-label="Sheets">
            {TABS.map((t) => (
              <NavLink key={t.to} to={t.to} end={t.to === '/'} className={({ isActive }) => (isActive ? 'active' : '')}>
                {t.label}
              </NavLink>
            ))}
          </nav>
          {headerRight && <div className="header-right">{headerRight}</div>}
        </header>
        {children}
      </div>
    </div>
  )
}

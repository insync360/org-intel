import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Routes, useLocation, useNavigate, type Location, type NavigateOptions } from 'react-router-dom'

/**
 * M12.1: every tab stays alive while you are on another one.
 *
 * A tab is rendered once you open it and then only hidden, never unmounted, so whatever it was doing goes on:
 * an answer keeps streaming, uploads keep going, filters, the open chat and the scroll position are where you left
 * them. Each tab remembers its own last address, and the header's tab links go back to it.
 * Signing out unmounts everything (the sign-in page replaces the app), so the next person starts clean.
 */

const SCREENS = ['knowledge', 'proof', 'how', 'account', 'admin']

/** Which tab an address belongs to: "/" and "/c/<chat>" are Ask; anything unknown is "other". */
export function tabOf(pathname: string): string {
  if (pathname === '/' || pathname.startsWith('/c/')) return 'ask'
  const first = pathname.split('/')[1] ?? ''
  return SCREENS.includes(first) ? first : 'other'
}

type Screen = { active: boolean; remember: (path: string) => void }
const ScreenContext = createContext<Screen>({ active: true, remember: () => {} })
const PathsContext = createContext<Record<string, string>>({})

/** The last address of every tab opened so far ({} outside KeepAlive: links use their own addresses). */
export const useTabPaths = () => useContext(PathsContext)

/** Is this screen the one on show? (Always true outside KeepAlive, e.g. in tests.) */
export const useScreenActive = () => useContext(ScreenContext).active

/** navigate() for a screen that may be hidden: a hidden screen only updates its own remembered address,
 *  so a finishing background task never pulls you away from the tab you are on. */
export function useScreenNavigate() {
  const navigate = useNavigate()
  const { active, remember } = useContext(ScreenContext)
  return useCallback((to: string, options?: NavigateOptions) => {
    if (active) navigate(to, options)
    else remember(to)
  }, [active, navigate, remember])
}

const at = (pathname: string): Location => ({ pathname, search: '', hash: '', state: null, key: `kept-${pathname}` })

/** Use instead of <Routes>: same children, but every visited tab stays mounted. */
export function KeepAlive({ children }: { children: ReactNode }) {
  const location = useLocation()
  const current = tabOf(location.pathname)
  const [kept, setKept] = useState<Record<string, Location>>({})
  useEffect(() => {
    setKept((k) => (k[current] === location ? k : { ...k, [current]: location }))
  }, [current, location])
  const locations = useMemo(() => ({ ...kept, [current]: location }), [kept, current, location])
  const paths = useMemo(
    () => Object.fromEntries(Object.entries(locations).map(([tab, l]) => [tab, l.pathname + l.search])),
    [locations],
  )
  const remember = useCallback((tab: string, path: string) => setKept((k) => ({ ...k, [tab]: at(path) })), [])
  useScrollPerTab(current)
  return (
    <PathsContext.Provider value={paths}>
      {Object.entries(locations).map(([tab, loc]) => (
        <Kept key={tab} tab={tab} active={tab === current} remember={remember}>
          <Routes location={loc}>{children}</Routes>
        </Kept>
      ))}
    </PathsContext.Provider>
  )
}

function Kept({ tab, active, remember, children }: {
  tab: string; active: boolean; remember: (tab: string, path: string) => void; children: ReactNode
}) {
  const value = useMemo(() => ({ active, remember: (path: string) => remember(tab, path) }), [active, remember, tab])
  return (
    <div className="screen" hidden={!active} data-tab={tab}>
      <ScreenContext.Provider value={value}>{children}</ScreenContext.Provider>
    </div>
  )
}

/** The window scrolls for every tab, so remember each tab's position and put it back when the tab shows again. */
function useScrollPerTab(current: string) {
  const positions = useRef<Record<string, number>>({})
  const shown = useRef(current)
  useEffect(() => {
    const save = () => { positions.current[shown.current] = window.scrollY }
    window.addEventListener('scroll', save, { passive: true })
    return () => window.removeEventListener('scroll', save)
  }, [])
  useLayoutEffect(() => {
    if (shown.current === current) return
    shown.current = current
    window.scrollTo?.(0, positions.current[current] ?? 0)
  }, [current])
}

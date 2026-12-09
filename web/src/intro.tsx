import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { apiGet } from './api/client'
import type { Intro } from './api/types'
import { useAuth } from './auth/auth'
import { useConfig } from './config'

// M12.1: the subtitle under the brand and the Ask page's starter questions come from the documents the person may
// see (GET /app/intro). Read again when the level changes or the documents do (Knowledge calls refresh()).
type IntroState = { intro: Intro | null; refresh: () => void }
const IntroContext = createContext<IntroState | null>(null)

export function IntroProvider({ children }: { children: ReactNode }) {
  const { level } = useAuth()
  const [intro, setIntro] = useState<Intro | null>(null)
  const [tick, setTick] = useState(0)
  const refresh = useCallback(() => setTick((t) => t + 1), [])
  useEffect(() => {
    const controller = new AbortController()
    apiGet<Intro>(`/app/intro?access_level=${encodeURIComponent(level)}`, controller.signal)
      .then(setIntro)
      .catch(() => { if (!controller.signal.aborted) setIntro(null) })
    return () => controller.abort()
  }, [level, tick])
  return <IntroContext.Provider value={{ intro, refresh }}>{children}</IntroContext.Provider>
}

/** The intro, or (outside the provider, e.g. in screen tests) the fixed text from the client config. */
export function useIntro(): IntroState & { loading: boolean } {
  const state = useContext(IntroContext)
  const config = useConfig()
  if (!state) {
    return { intro: { site: config.site, about: '', questions: config.example_questions.map((q) => q.text), documents: null },
      refresh: () => {}, loading: false }
  }
  return { ...state, loading: state.intro === null }
}

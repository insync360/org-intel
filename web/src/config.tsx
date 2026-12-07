import { createContext, useContext, type ReactNode } from 'react'
import { explain } from './api/client'
import type { AppConfig } from './api/types'
import { useApi } from './api/useApi'

// The client's facts (brand, site, roles, labels) come from GET /app/config; the web code has none of its own.
const ConfigContext = createContext<AppConfig | null>(null)

export function ConfigProvider({ children }: { children: ReactNode }) {
  const { data, error } = useApi<AppConfig>('/app/config')
  if (error) {
    return <div className="page"><div className="notice error" role="alert">{explain(error)}</div></div>
  }
  if (!data) return <div className="page"><div className="notice">Loading…</div></div>
  return <ConfigContext.Provider value={data}>{children}</ConfigContext.Provider>
}

/** For tests and stories: provide a config directly. */
export function StaticConfig({ config, children }: { config: AppConfig; children: ReactNode }) {
  return <ConfigContext.Provider value={config}>{children}</ConfigContext.Provider>
}

export function useConfig(): AppConfig {
  const config = useContext(ConfigContext)
  if (!config) throw new Error('useConfig outside ConfigProvider')
  return config
}

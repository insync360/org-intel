import { useEffect, useState } from 'react'
import { apiGet } from './client'

export type Loaded<T> = { data?: T; error?: unknown; loading: boolean }

/** GET a path once (and again when it changes). Enough for the read-only screens. */
export function useApi<T>(path: string | null): Loaded<T> {
  const [state, setState] = useState<Loaded<T>>({ loading: path !== null })
  useEffect(() => {
    if (path === null) return
    const controller = new AbortController()
    setState({ loading: true })
    apiGet<T>(path, controller.signal)
      .then((data) => setState({ data, loading: false }))
      .catch((error) => {
        if (!controller.signal.aborted) setState({ error, loading: false })
      })
    return () => controller.abort()
  }, [path])
  return state
}

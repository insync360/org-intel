import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import type { AppConfig } from '../api/types'
import { StaticConfig } from '../config'
import appConfig from './fixtures/app-config.json'

export const CONFIG = appConfig as unknown as AppConfig

/** Render a screen inside the router and the client config, at a path. */
export function renderAt(ui: ReactNode, path = '/') {
  return render(<MemoryRouter initialEntries={[path]}><StaticConfig config={CONFIG}>{ui}</StaticConfig></MemoryRouter>)
}

/** Replace fetch: each /api path (without query) → a JSON body, or a status code for an error. */
export function mockApi(routes: Record<string, unknown | number>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://test')
    const key = url.pathname.replace(/^\/api/, '') + url.search
    const hit = key in routes ? routes[key] : routes[url.pathname.replace(/^\/api/, '')]
    if (hit === undefined) return new Response(JSON.stringify({ detail: `no mock for ${key}` }), { status: 404 })
    if (typeof hit === 'number') return new Response(JSON.stringify({ detail: 'mocked error' }), { status: hit })
    return new Response(JSON.stringify(hit), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

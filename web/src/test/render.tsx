import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import type { AppConfig } from '../api/types'
import { StaticAuth, type Me } from '../auth/auth'
import { StaticConfig } from '../config'
import appConfig from './fixtures/app-config.json'

export const CONFIG = appConfig as unknown as AppConfig

export const ADMIN: Me = { username: 'boss', display_name: 'Bo', role: 'Administrator', access_level: 'confidential',
  admin: true, view_levels: ['public', 'internal', 'confidential'] }
export const ENGINEER: Me = { username: 'quality', display_name: 'Quinn', role: 'Quality engineer',
  access_level: 'internal', admin: false, view_levels: ['public', 'internal'] }

/** Render a screen inside the router, a signed-in user (an admin unless given) and the client config, at a path. */
export function renderAt(ui: ReactNode, path = '/', me: Me = ADMIN) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <StaticAuth me={me}><StaticConfig config={CONFIG}>{ui}</StaticConfig></StaticAuth>
    </MemoryRouter>,
  )
}

/** Replace fetch: each /api path (without query) → a JSON body, or a status code for an error.
 *  A function value gets the request (method, body) and returns the body or a status. */
export function mockApi(routes: Record<string, unknown | number | ((init: RequestInit) => unknown)>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), 'http://test')
    const key = url.pathname.replace(/^\/api/, '') + url.search
    const method = (init.method ?? 'GET').toUpperCase()
    const pick = (k: string) => routes[`${method} ${k}`] ?? routes[k]
    let hit = pick(key) ?? pick(url.pathname.replace(/^\/api/, ''))
    if (typeof hit === 'function') hit = (hit as (i: RequestInit) => unknown)(init)
    if (hit === undefined) return new Response(JSON.stringify({ detail: `no mock for ${method} ${key}` }), { status: 404 })
    if (typeof hit === 'number') return new Response(JSON.stringify({ detail: 'mocked error' }), { status: hit })
    return new Response(JSON.stringify(hit), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

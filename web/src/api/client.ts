// Every call goes to /api/... on the page's own address (the dev server or Caddy forwards it to the API).
// M12: the browser sends the login cookie with each call; a 401 means "signed out", and the app shows the sign-in page.
export const API_BASE = '/api'

/** Fired on window when any call gets 401: the session ended (signed out elsewhere, expired, disabled). */
export const SIGNED_OUT_EVENT = 'kb:signed-out'

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(API_BASE + path, { credentials: 'same-origin', ...init })
  if (response.status === 401 && !path.startsWith('/auth/login')) window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
  if (!response.ok) throw new ApiError(response.status, await detail(response))
  return response
}

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function detail(response: Response): Promise<string> {
  try {
    const body = await response.json()
    return typeof body?.detail === 'string' ? body.detail : JSON.stringify(body?.detail ?? body)
  } catch {
    return response.statusText
  }
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  return (await (await call(path, { signal })).json()) as T
}

/** POST, PATCH or DELETE with a JSON body. */
export async function apiSend<T>(method: 'POST' | 'PATCH' | 'DELETE', path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method }
  if (body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' }
    init.body = JSON.stringify(body)
  }
  return (await (await call(path, init)).json()) as T
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  return apiSend<T>('POST', path, body)
}

/** A plain sentence for the page: what went wrong and what to do. */
export function explain(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return error.message || 'Please sign in again.'
    if (error.status === 403) return 'Only an administrator can do this.'
    if (error.status === 404) return `Not found: ${error.message}`
    if (error.status >= 500) return `The API had a problem (${error.status}). Is ./dev.ps1 run running? ${error.message}`
    return `${error.status}: ${error.message}`
  }
  if (error instanceof TypeError) return 'Cannot reach the API. Start it with ./dev.ps1 run.'
  return String(error)
}

/** Send one file as multipart form data (POST /documents). */
export async function apiUpload<T>(path: string, file: File): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  return (await (await call(path, { method: 'POST', body: form })).json()) as T
}

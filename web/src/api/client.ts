// Every call goes to /api/... on the page's own address. The dev server (and Caddy in M10) adds the API key.
export const API_BASE = '/api'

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
  const response = await fetch(API_BASE + path, { signal })
  if (!response.ok) throw new ApiError(response.status, await detail(response))
  return (await response.json()) as T
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(API_BASE + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new ApiError(response.status, await detail(response))
  return (await response.json()) as T
}

/** A plain sentence for the page: what went wrong and what to do. */
export function explain(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'The API refused the key. Set API_KEY in .env and restart ./dev.ps1 web.'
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
  const response = await fetch(API_BASE + path, { method: 'POST', body: form })
  if (!response.ok) throw new ApiError(response.status, await detail(response))
  return (await response.json()) as T
}

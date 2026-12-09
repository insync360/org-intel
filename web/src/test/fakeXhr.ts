import { vi } from 'vitest'

/** A stand-in XMLHttpRequest for upload tests: reports progress in two steps, then answers `reply` (or `status`). */
export function fakeXhr(reply: unknown, status = 202) {
  const sent: { url: string; body: unknown }[] = []
  class FakeXhr {
    status = 0
    statusText = ''
    responseText = ''
    responseType = ''
    withCredentials = false
    upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null }
    onload: (() => void) | null = null
    onerror: (() => void) | null = null
    onabort: (() => void) | null = null
    private url = ''
    open(_method: string, url: string) { this.url = url }
    abort() { this.onabort?.() }
    send(body: unknown) {
      sent.push({ url: this.url, body })
      setTimeout(() => {
        this.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 100 })
        this.upload.onprogress?.({ lengthComputable: true, loaded: 100, total: 100 })
        this.status = status
        this.responseText = JSON.stringify(reply)
        this.onload?.()
      }, 10)
    }
  }
  vi.stubGlobal('XMLHttpRequest', FakeXhr)
  return sent
}

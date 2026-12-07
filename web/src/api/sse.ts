import { API_BASE, ApiError, SIGNED_OUT_EVENT } from './client'
import type { Answer, TraceEvent } from './types'

export type SseMessage = { event: string; data: string }

/**
 * Splits a server-sent-event text stream into messages. Text arrives in pieces of any size, so a message can be cut
 * anywhere: feed() keeps the unfinished end and returns only complete messages (a blank line ends each one).
 */
export class SseParser {
  private buffer = ''

  feed(text: string): SseMessage[] {
    this.buffer += text.replace(/\r\n?/g, '\n')
    const messages: SseMessage[] = []
    let end: number
    while ((end = this.buffer.indexOf('\n\n')) >= 0) {
      const block = this.buffer.slice(0, end)
      this.buffer = this.buffer.slice(end + 2)
      const message = parseBlock(block)
      if (message) messages.push(message)
    }
    return messages
  }
}

function parseBlock(block: string): SseMessage | null {
  let event = 'message'
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (line.startsWith(':')) continue // a comment (keep-alive ping)
    const colon = line.indexOf(':')
    const field = colon < 0 ? line : line.slice(0, colon)
    const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '')
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
  }
  return data.length ? { event, data: data.join('\n') } : null
}

/** Reads a fetch body as server-sent events, yielding each message as soon as it is complete. */
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseMessage> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  const parser = new SseParser()
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      yield* parser.feed(decoder.decode(value, { stream: true }))
    }
    yield* parser.feed(decoder.decode() + '\n\n') // whatever was left without a final blank line
  } finally {
    reader.releaseLock()
  }
}

/** M12: the server reads the history from the saved chat (chat_id); a new chat has none. */
export type AskBody = { question: string; access_level: string; chat_id?: string | null }

export const FINAL_STEPS = ['answered', 'declined', 'error']

/**
 * POST /ask/stream: calls onEvent for every step while the question is worked out (the live route), and resolves
 * with the final answer once the stream ends (after the answer come `suggested` and `saved`). An `error` event, or a
 * stream that ends without an answer, rejects.
 */
export async function askStream(body: AskBody, onEvent: (e: TraceEvent) => void, signal?: AbortSignal): Promise<Answer> {
  const response = await fetch(`${API_BASE}/ask/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body),
    signal,
    credentials: 'same-origin',
  })
  if (response.status === 401) window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
  if (!response.ok || !response.body) {
    let message = response.statusText
    try { message = (await response.json())?.detail ?? message } catch { /* not JSON */ }
    throw new ApiError(response.status, typeof message === 'string' ? message : JSON.stringify(message))
  }
  let answer: Answer | null = null
  for await (const message of readSse(response.body)) {
    const event = JSON.parse(message.data) as TraceEvent
    onEvent(event)
    if (event.step === 'error') throw new ApiError(500, String(event.detail ?? 'the answer failed'))
    if (event.step === 'answered' || event.step === 'declined') answer = event.answer as Answer
  }
  if (!answer) throw new ApiError(502, 'The answer stream ended before an answer arrived')
  return answer
}

/** Reads a recorded stream (test fixtures, the same text the server sends) into events. */
export function parseRecordedStream(text: string): TraceEvent[] {
  return new SseParser().feed(text + '\n\n').map((m) => JSON.parse(m.data) as TraceEvent)
}

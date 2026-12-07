import { describe, expect, it } from 'vitest'
import { parseRecordedStream, readSse, SseParser } from './sse'
import followUp from '../test/fixtures/stream-follow-up.txt?raw'

describe('SseParser', () => {
  it('returns only complete messages, however the text is cut', () => {
    const text = 'event: routed\ndata: {"step":"routed","elapsed_ms":5}\n\nevent: answered\ndata: {"a"'
    const p = new SseParser()
    const first = p.feed(text.slice(0, 20))
    const second = p.feed(text.slice(20))
    expect(first).toEqual([])
    expect(second).toEqual([{ event: 'routed', data: '{"step":"routed","elapsed_ms":5}' }])
    expect(p.feed(':1}\n\n')).toEqual([{ event: 'answered', data: '{"a":1}' }])
  })

  it('joins multi-line data, ignores comments, accepts CRLF', () => {
    expect(new SseParser().feed(': ping\r\nevent: x\r\ndata: line 1\r\ndata: line 2\r\n\r\n'))
      .toEqual([{ event: 'x', data: 'line 1\nline 2' }])
  })
})

describe('readSse', () => {
  it('reads a real recorded stream split into small chunks', async () => {
    const bytes = new TextEncoder().encode(followUp)
    const stream = new ReadableStream<Uint8Array>({
      start(c) { for (let i = 0; i < bytes.length; i += 37) c.enqueue(bytes.slice(i, i + 37)); c.close() },
    })
    const events = []
    for await (const m of readSse(stream)) events.push(m.event)
    expect(events).toEqual(['understood', 'rewritten', 'routed', 'sql_written', 'guarded', 'rows_found', 'answered'])
    expect(parseRecordedStream(followUp).map((e) => e.step)).toEqual(events)
  })
})

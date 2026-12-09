import { describe, expect, it } from 'vitest'
import type { Answer } from '../../api/types'
import { parseRecordedStream } from '../../api/sse'
import sql from '../../test/fixtures/stream-sql.txt?raw'
import {
  blocks, copyText, declineText, fileUrl, groupChats, inlineParts, recordRows, sourceCards, suggestionsOf, turnsFromChat,
  withCitationMarks, type Turn,
} from './askModel'
import type { StoredMessage } from '../../api/types'

const events = parseRecordedStream(sql)
const answer = events[events.length - 1].answer as Answer
const turn: Turn = { id: 1, question: answer.question, level: 'confidential', roleLabel: 'Procurement manager', events, answer }

describe('askModel', () => {
  it('turns [1][2] and [1, 3] into citation marks, and **x** into bold', () => {
    expect(inlineParts('Torque is **52 Nm** [1][2], see [1, 3].')).toEqual([
      { text: 'Torque is ' }, { strong: '52 Nm' }, { text: ' ' }, { cite: 1 }, { cite: 2 }, { text: ', see ' },
      { cite: 1 }, { cite: 3 }, { text: '.' },
    ])
  })

  it('SQL answers name documents: those names get their citation numbers', () => {
    expect(withCitationMarks(answer.answer, answer.citations)).toMatch(/CTR\u20112026\u2011003 \[1\] and CTR\u20112026\u2011009 \[2\]/)
    expect(withCitationMarks('Two contracts.', answer.citations)).toBe('Two contracts. [1][2]')
    expect(withCitationMarks('Already marked [1].', answer.citations)).toBe('Already marked [1].')
  })

  it('keeps paragraphs and lists apart', () => {
    expect(blocks('Two contracts:\n- A [1]\n- B [2]\nDone.')).toEqual([
      { kind: 'p', text: 'Two contracts:' }, { kind: 'list', items: ['A [1]', 'B [2]'] }, { kind: 'p', text: 'Done.' },
    ])
  })

  it('record table from a real SQL answer', () => {
    const rows = Object.fromEntries(recordRows(turn))
    expect(rows['Answered from']).toBe('Contracts table')
    expect(rows.Sources).toBe('2 documents')
    expect(rows.Access).toBe('Confidential')
    expect(rows.Time).toMatch(/^\d+\.\d\d s$/)
  })

  it('a saved chat comes back as turns with its route, level and rating', () => {
    const stored = { id: 9, question: answer.question, answer, events, access_level: 'internal', feedback: -1, comment: null,
      created_at: '2026-01-01T00:00:00Z' } as StoredMessage
    const [t] = turnsFromChat([stored], 'Quality engineer')
    expect(t).toMatchObject({ question: answer.question, level: 'internal', messageId: 9, feedback: -1, roleLabel: 'Quality engineer' })
    expect(t.events).toBe(events)
  })

  it('groups chats by day, newest first', () => {
    const now = new Date('2026-12-08T15:00:00')
    const at = (iso: string, id: string) => ({ id, title: id, created_at: iso, updated_at: iso })
    const groups = groupChats([at('2026-12-01T10:00:00', 'week'), at('2026-12-08T09:00:00', 'today'),
      at('2026-12-07T20:00:00', 'yesterday'), at('2026-10-01T10:00:00', 'old'), at('2026-12-08T14:00:00', 'today2')], now)
    expect(groups.map((g) => [g.label, g.chats.map((c) => c.id)])).toEqual([
      ['Today', ['today2', 'today']], ['Yesterday', ['yesterday']], ['Previous 7 days', ['week']], ['Older', ['old']]])
  })

  it('copy gives the answer with plain hyphens, then numbered sources', () => {
    const text = copyText(answer)
    expect(text).toMatch(/CTR-2026-003 \[1\]/)
    expect(text).toContain(['', '', 'Sources:', '[1] CTR-2026-003'].join(String.fromCharCode(10)))
  })

  it('suggested questions come from the suggested event', () => {
    expect(suggestionsOf(turn)).toEqual([])
    const withSuggestions: Turn = { ...turn, events: [...events, { step: 'suggested', elapsed_ms: 1, questions: ['When does it end?'] }] }
    expect(suggestionsOf(withSuggestions)).toEqual(['When does it end?'])
  })

  it('one source card per document, and a file link at the cited page and level', () => {
    const cards = sourceCards(answer)
    expect(cards.map((c) => c.doc_no)).toEqual(['CTR-2026-003', 'CTR-2026-009'])
    expect(fileUrl(cards[0], 'confidential', '/api')).toBe('/api/documents/CTR-2026-003.pdf/file?access_level=confidential#page=1')
  })

  it('declines explain themselves', () => {
    expect(declineText({ ...answer, found: false, declined_reason: 'unknown_id' })).toMatch(/code/)
    expect(declineText({ ...answer, found: false, declined_reason: 'low_score' })).toMatch(/Access rules/)
  })
})

describe('M12.1: a decline says what really happened', () => {
  it('does not blame access when the passages were read', async () => {
    const { declineHeadline, declineText } = await import('./askModel')
    const a = (reason: string) => ({ declined_reason: reason }) as unknown as Parameters<typeof declineHeadline>[0]
    expect(declineHeadline(a('llm_not_found'))).toBe('Not found in the documents')
    expect(declineHeadline(a('llm_no_reply'))).toBe('No answer this time')
    expect(declineText(a('llm_no_reply'))).toMatch(/ran out of room/)
    expect(declineHeadline(a('low_score'))).toBe('Not found in the documents you can access')
  })
})

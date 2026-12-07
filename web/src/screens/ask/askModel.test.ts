import { describe, expect, it } from 'vitest'
import type { Answer } from '../../api/types'
import { parseRecordedStream } from '../../api/sse'
import sql from '../../test/fixtures/stream-sql.txt?raw'
import { blocks, declineText, withCitationMarks, fileUrl, historyFor, inlineParts, recordRows, sourceCards, type Turn } from './askModel'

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

  it('history: only answered turns, question and answer text', () => {
    const pending: Turn = { ...turn, id: 2, answer: undefined }
    expect(historyFor([turn, pending])).toEqual([{ question: answer.question, answer: answer.answer }])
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

import { useConfig } from '../config'
import { Frame } from '../shell/Frame'

/** "nvidia/nemotron-3.5-super" → "nemotron-3.5-super": the model in use, from settings (never typed in here). */
const model = (id: string) => id.split('/').pop() ?? id

const TOP = ['Document', 'Extract', 'Classify', 'Chunk', 'Metadata', 'Facts', 'Summary', 'Embed']
const BOTTOM: { label: string; x: number; colour: string; big?: 'router' | 'answer' }[] = [
  { label: 'Question', x: 40, colour: 'var(--lime)' },
  { label: 'Understood', x: 150, colour: 'var(--lime)' },
  { label: 'Router', x: 260, colour: 'var(--text)', big: 'router' },
  { label: 'Graph line', x: 370, colour: 'var(--grey-future)' },
  { label: 'Facts line', x: 590, colour: 'var(--lime)' },
  { label: 'Search line', x: 810, colour: 'var(--magenta)' },
  { label: 'Decline check', x: 920, colour: 'var(--lime)' },
  { label: 'Answer', x: 1040, colour: 'var(--lime)', big: 'answer' },
]
const BOXES = [
  { x: 280, title: 'Graph', text: 'Neo4j, next (today built from the facts)', border: '2px dashed var(--grey-future)' },
  { x: 500, title: 'Facts', text: 'Postgres, row-level access', border: '2px solid var(--lime)' },
  { x: 720, title: 'Passages', text: 'Milvus, meaning and keywords', border: '2px solid var(--magenta)' },
]
const label = { position: 'absolute', textAlign: 'center', fontSize: 14, fontWeight: 600 } as const

function SystemMap() {
  return (
    <section aria-label="System map" className="scroll" style={{ padding: 24, background: 'var(--surface)', border: '1px solid var(--lime)' }}>
      <div style={{ position: 'relative', width: 1100, height: 540 }}>
        <svg aria-hidden="true" width="1100" height="540" viewBox="0 0 1100 540" style={{ position: 'absolute', inset: 0, fill: 'none' }}>
          <defs><filter id="hglow" x="-5%" y="-50%" width="110%" height="200%"><feGaussianBlur stdDeviation="3" /></filter></defs>
          <path d="M40 80 H810 M40 450 H1040" stroke="var(--lime)" strokeWidth="9" opacity="0.35" filter="url(#hglow)" />
          <path d="M40 80 H810" stroke="var(--lime)" strokeWidth="4" />
          <path d="M40 450 H1040" stroke="var(--lime)" strokeWidth="4" />
          <path d="M370 80 V226" stroke="var(--grey-future)" strokeWidth="3" strokeDasharray="7 6" />
          <path d="M590 80 V226" stroke="var(--lime)" strokeWidth="2" opacity="0.8" />
          <path d="M810 80 V226" stroke="var(--lime)" strokeWidth="2" opacity="0.8" />
          <path d="M370 292 V450" stroke="var(--grey-future)" strokeWidth="5" strokeDasharray="9 7" />
          <path d="M590 292 V450" stroke="var(--lime)" strokeWidth="5" />
          <path d="M810 292 V450" stroke="var(--magenta)" strokeWidth="5" />
          {TOP.map((_, i) => <circle key={i} cx={40 + 110 * i} cy="80" r="8" fill="var(--page)" stroke="var(--lime)" strokeWidth="3" />)}
          {BOTTOM.map((s) =>
            s.big === 'router' ? <rect key={s.label} x={s.x - 16} y="434" width="32" height="32" rx="16" fill="var(--page)" stroke="var(--text)" strokeWidth="3" />
            : s.big === 'answer' ? <circle key={s.label} cx={s.x} cy="450" r="14" fill="var(--text)" stroke="var(--lime)" strokeWidth="3" />
            : <circle key={s.label} cx={s.x} cy="450" r="8" fill="var(--page)" stroke={s.colour} strokeWidth="3" />)}
        </svg>
        {TOP.map((t, i) => <div key={t} style={{ ...label, left: -10 + 110 * i, top: 42, width: 100 }}>{t}</div>)}
        {BOXES.map((b) => (
          <div key={b.title} style={{ position: 'absolute', left: b.x, top: 226, width: 180, height: 66, padding: '8px 12px', display: 'flex',
            alignItems: 'center', justifyContent: 'center', textAlign: 'center', background: 'var(--surface)', border: b.border,
            fontSize: 12.5, lineHeight: '16px', color: 'var(--text-muted)' }}>
            <span><b style={{ color: 'var(--text)', fontSize: 14, fontWeight: 600 }}>{b.title}</b><br />{b.text}</span>
          </div>
        ))}
        {BOTTOM.map((s) => <div key={s.label} style={{ ...label, left: s.x - 55, top: 472, width: 110 }}>{s.label}</div>)}
        <div className="muted" style={{ position: 'absolute', left: 0, top: 0, fontSize: 13 }}>When a document arrives</div>
        <div className="muted" style={{ position: 'absolute', left: 0, top: 406, fontSize: 13 }}>When someone asks</div>
        <div style={{ position: 'absolute', left: 330, top: 494, width: 520, height: 10, border: '1.5px solid var(--text-muted)', borderTop: 0 }} />
        <div className="muted" style={{ position: 'absolute', left: 330, top: 508, width: 520, textAlign: 'center', fontSize: 12.5 }}>
          The router sends each question down one of these three lines</div>
        <div className="muted" style={{ position: 'absolute', left: 380, top: 150, width: 110, fontSize: 12.5 }}>entities, next</div>
      </div>
    </section>
  )
}

export function How() {
  const { models } = useConfig()
  const work = [
    ['Extract', 'NVIDIA NeMo Retriever, next (today: our PDF reader)'],
    ['Facts, Summary, Classify', model(models.facts_summary)],
    ['Embed, question and passages', model(models.embed)],
    ['Router, SQL, Answer', model(models.router_sql_answer)],
    ['Follow-up rewrite', model(models.rewrite)],
    ['Search line', model(models.rerank)],
  ]
  const around = [
    ['Evaluation', 'Golden test questions with known answers, scored before every change ships. Results on the Proof sheet.'],
    ['Access', 'The same access rule applies on every line: the database filters rows, search filters passages.'],
    ['Serving', "A web API and this interface. Today on a laptop with Docker; in production on the client's own GPUs with SSO."],
    ['Per company', 'One engine. Each company gets its own configuration: document types, fields to extract, graph schema, access levels.'],
  ]
  return (
    <Frame>
      <main className="main">
        <div className="title">
          <h1>How it works</h1>
          <p>Two lines. The top one runs when a document arrives and pulls out structure: facts, summaries, passages. The
            bottom one runs when someone asks, and takes the line that fits the question.</p>
        </div>
        <SystemMap />
        <div className="row">
          <section className="section">
            <h2>Where NVIDIA models do the work</h2>
            <table className="table"><tbody>
              {work.map(([a, b]) => <tr key={a}><td className="strong">{a}</td><td className="note">{b}</td></tr>)}
            </tbody></table>
          </section>
          <section className="section">
            <h2>Around both lines</h2>
            <table className="table"><tbody>
              {around.map(([a, b]) => <tr key={a}><td className="strong" style={{ whiteSpace: 'nowrap' }}>{a}</td><td className="note">{b}</td></tr>)}
            </tbody></table>
          </section>
        </div>
      </main>
    </Frame>
  )
}

import { explain } from '../../api/client'
import type { CompareView, RegisterTotals, RunView } from '../../api/types'
import { useApi } from '../../api/useApi'
import { useConfig } from '../../config'
import { Frame } from '../../shell/Frame'
import { latencyText, of, openItemRows, outcomeRows, qualityRows, runDate, typeRows } from './proofModel'

/** Proof: an inspection report. Every number comes from the latest evaluation runs via the API. */
export function Proof() {
  const config = useConfig()
  const compare = useApi<CompareView>('/eval/compare')
  const latest = useApi<RunView>(`/eval/latest?label=${encodeURIComponent(config.proof.current)}`)
  // The latency run is the same label with "-no-cache" (scripts/evaluate.py --no-cache); optional
  const timing = useApi<RunView>(`/eval/latest?label=${encodeURIComponent(config.proof.current + '-no-cache')}`)
  const top = config.access_levels[config.access_levels.length - 1]  // the whole register, not one role's view
  const register = useApi<{ totals: RegisterTotals }>(`/documents?latest=true&access_level=${top}`)

  const error = compare.error ?? latest.error
  if (error) return <Frame><main className="main"><div className="notice error" role="alert">{explain(error)}</div></main></Frame>
  if (!compare.data || !latest.data) return <Frame><main className="main"><div className="notice">Loading the latest runs…</div></main></Frame>

  const c = compare.data
  const b = c.b.metrics
  const answerable = b.accuracy.whole ?? 0
  const unanswerable = b.not_found_recall.whole ?? 0
  const questions = c.b.meta.questions ?? answerable + unanswerable
  const latency = timing.data ? latencyText(timing.data.metrics, timing.data.meta.cache) : null

  return (
    <Frame>
      <main className="main">
        <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 24, alignItems: 'flex-start' }}>
          <div className="title" style={{ maxWidth: 620 }}>
            <h1>Proof</h1>
            <p>An inspection report for the answer engine: {questions} test questions with known answers, each tagged
              by the way search-based AI usually fails.</p>
          </div>
          <table className="record" aria-label="Test record">
            <tbody>
              <tr><th scope="row">Run</th><td>{runDate(c.b.meta.run)}</td></tr>
              <tr><th scope="row">Documents</th><td>{register.data ? `${register.data.totals.documents} in the register` : '–'}</td></tr>
              <tr><th scope="row">Questions</th><td>{answerable} answerable, {unanswerable} unanswerable</td></tr>
              <tr><th scope="row">Graded by</th><td>LLM judge against known answers; predictions written first</td></tr>
            </tbody>
          </table>
        </div>
        {!c.same_questions && (
          <div className="notice" role="note">The two runs used different question sets ({c.a.meta.run}, {c.b.meta.run}).</div>
        )}

        <section className="section">
          <h2>Outcome: smart router off and on</h2>
          <div className="scroll">
            <table className="table">
              <thead><tr><th>Measure</th><th>What it means</th><th className="num">Router off</th><th className="num">Router on</th></tr></thead>
              <tbody>
                {outcomeRows(c).map((r) => (
                  <tr key={r.measure}>
                    <td className="strong">{r.measure}</td>
                    <td className="note">{r.means}</td>
                    <td className="num">{r.off}</td>
                    <td className={`num ${r.better ? 'on' : 'on-same'}`}>{r.on}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <div className="row">
          <section className="section">
            <h2>RAG quality metrics, router on</h2>
            <div className="scroll">
              <table className="table">
                <tbody>
                  {qualityRows(b, config.k).map((r) => (
                    <tr key={r.measure}><td className="strong">{r.measure}</td><td className="big">{r.value}</td><td className="note">{r.means}</td></tr>
                  ))}
                  {latency && (
                    <tr><td className="strong">Latency per question</td><td className="big">{timing.data!.metrics.latency_p50_s.value!.toFixed(1)} s</td>
                      <td className="note">median with real model calls; {latency} (free API tier, shared GPUs)</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="section">
            <h2>Correct answers by question type</h2>
            <div className="scroll">
              <table className="table">
                <thead><tr>
                  <th>Type</th>
                  <th><span className="key"><span><i style={{ background: 'var(--grey-bar)' }} />off</span><span><i style={{ background: 'var(--lime)' }} />on</span></span></th>
                  <th className="num">Off</th><th className="num">On</th>
                </tr></thead>
                <tbody>
                  {typeRows(c, config.failure_type_labels).map((t) => (
                    <tr key={t.type}>
                      <td className="strong" style={{ width: '38%' }}>{t.label}</td>
                      <td><div className="bars" aria-hidden="true">
                        <div className="bar"><div className="off" style={{ width: `${t.offPct}%` }} /></div>
                        <div className="bar"><div className="on" style={{ width: `${t.onPct}%` }} /></div>
                      </div></td>
                      <td className="num note">{of(t.off.correct, t.off.answerable)}</td>
                      <td className={`num ${t.better ? 'on' : 'on-same'}`}>{of(t.on.correct, t.on.answerable)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>

        {config.open_items.length > 0 && (
          <section className="section">
            <h2>Open items</h2>
            <div className="scroll">
              <table className="table">
                <thead><tr><th>Item</th><th>Score now</th><th>Fix</th><th>Status</th></tr></thead>
                <tbody>
                  {openItemRows(config.open_items, c, latest.data.rows).map((r) => (
                    <tr key={r.item}><td className="strong">{r.item}</td><td className="note">{r.score}</td><td>{r.fix}</td><td className="note">{r.status}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </main>
    </Frame>
  )
}

import { useScenario } from '../useScenario'
import { Badge, ErrorNote, RawLog, RunBar } from './Shared'

const BADGE_KIND = {
  ok: 'ok',
  input_shift: 'info',
  incident_opened: 'fail',
  incident_ongoing: 'warn',
  incident_recovering: 'warn',
  incident_stable: 'ok',
}

const fmtFlags = (f) => (Object.keys(f).length ? JSON.stringify(f) : '{}')
const pct0 = (x) => `${Math.round(x * 100)}%`

function windowLines(e) {
  const cause = e.cause_hint ? `  (${e.cause_hint})` : ''
  const lines = [
    '',
    `[window ${e.index}] ${e.label}`,
    `  detector: ${e.event}${cause}`,
    `  simulator-only ground truth: true success ${(e.true_success * 100).toFixed(1)}%; flags=${fmtFlags(e.flags)}`,
  ]
  e.signals.forEach((s) => lines.push(`    - ${s.kind.padEnd(8)} ${s.feature.padEnd(24)} ${s.detail || s.score}`))
  e.actions.forEach((a) => lines.push(`    -> ${a}`))
  return lines
}

function tailLines(events) {
  const lines = []
  for (const e of events) {
    if (e.type === 'baseline') lines.unshift(`baseline window: ${e.runs} runs; flags=${fmtFlags(e.flags)}`)
    if (e.type === 'section') lines.push('', `${'='.repeat(8)} ${e.title} ${'='.repeat(8)}`)
    if (e.type === 'labeling') lines.push(`labeled ${e.labeled} suspect production traces and promoted them to the regression set (${e.regression_total} cases)`)
    if (e.type === 'canary') {
      lines.push(`canary of the 'small' tier  healthy=${pct0(e.healthy)}  now (still degraded)=${pct0(e.during)}`)
      lines.push(`  release?  ${e.release_recommended ? 'yes' : 'no, keep mitigation'}`)
    }
    if (e.type === 'canary_after') {
      lines.push(`provider recovers -> canary=${pct0(e.after)}  release? ${e.release_recommended ? 'yes' : 'no'}`)
      if (e.released) lines.push(`  released: [${e.released.map((r) => `'${r}'`).join(', ')}] -> flags = ${fmtFlags(e.flags)}`)
    }
    if (e.type === 'artifacts') lines.push(`artifacts in ${e.workdir}: incidents.jsonl, needs_label.jsonl, regression.jsonl, traces.db, flags.json`)
  }
  return lines
}

export default function ProdPanel() {
  const { events, status, error, run } = useScenario('prod')
  const baseline = events.find((e) => e.type === 'baseline')
  const windows = events.filter((e) => e.type === 'window')
  const section = events.find((e) => e.type === 'section')
  const labeling = events.find((e) => e.type === 'labeling')
  const canary = events.find((e) => e.type === 'canary')
  const canaryAfter = events.find((e) => e.type === 'canary_after')
  const artifacts = events.find((e) => e.type === 'artifacts')

  const log = [...windows.flatMap(windowLines), ...tailLines(events.filter((e) => e.type !== 'window'))]

  return (
    <div className="panel">
      <RunBar
        title="Production telemetry -> drift -> incident -> mitigation -> learning loop"
        subtitle="~55s: baseline window, 5 production windows, suspect-trace labeling, canary release decision"
        status={status}
        onRun={run}
      />
      <ErrorNote message={error} />
      {baseline && <div className="muted">baseline window: {baseline.runs} runs; flags={fmtFlags(baseline.flags)}</div>}

      {windows.length > 0 && (
        <div className="window-track">
          {windows.map((w) => (
            <div key={w.index} className="window-card">
              <div className="idx">window {w.index}</div>
              <div className="label">{w.label}</div>
              <Badge kind={BADGE_KIND[w.event] ?? 'neutral'}>{w.event.replaceAll('_', ' ')}</Badge>
              {w.cause_hint && <div className="muted" style={{ marginTop: 6 }}>{w.cause_hint}</div>}
              <div className="muted" style={{ marginTop: 6 }}>true success {(w.true_success * 100).toFixed(1)}%</div>
              <div className="muted">flags={fmtFlags(w.flags)}</div>
              {w.signals.map((s, i) => (
                <div key={i} className="muted" style={{ fontSize: '0.75rem' }}>{s.feature}: {s.detail || s.score}</div>
              ))}
              {w.actions.map((a, i) => <div key={i} className="muted" style={{ fontSize: '0.75rem' }}>→ {a}</div>)}
            </div>
          ))}
        </div>
      )}

      {section && <h3 style={{ marginTop: 20 }}>{section.title}</h3>}

      {labeling && (
        <div className="muted">
          labeled {labeling.labeled} suspect production traces and promoted them to the regression set ({labeling.regression_total} cases)
        </div>
      )}

      {canary && (
        <div className="bars" style={{ marginTop: 12 }}>
          <div className="bar-row">
            <div className="bar-label">healthy</div>
            <div className="bar-track"><div className="bar-fill" style={{ width: `${canary.healthy * 100}%` }} /></div>
            <div className="bar-value">{pct0(canary.healthy)}</div>
          </div>
          <div className="bar-row">
            <div className="bar-label">during degradation</div>
            <div className="bar-track"><div className="bar-fill" style={{ width: `${canary.during * 100}%`, background: 'var(--warn)' }} /></div>
            <div className="bar-value">{pct0(canary.during)}</div>
          </div>
          <div>
            <Badge kind={canary.release_recommended ? 'ok' : 'warn'}>
              {canary.release_recommended ? 'release ok' : 'keep mitigation'}
            </Badge>
          </div>
        </div>
      )}

      {canaryAfter && (
        <div className="chip" style={{ display: 'block', marginTop: 10 }}>
          provider recovers → canary={pct0(canaryAfter.after)}{' '}
          <Badge kind={canaryAfter.release_recommended ? 'ok' : 'warn'}>
            {canaryAfter.release_recommended ? 'released' : 'no release'}
          </Badge>
          {canaryAfter.released && (
            <div className="muted" style={{ marginTop: 4 }}>
              released {JSON.stringify(canaryAfter.released)} → flags={fmtFlags(canaryAfter.flags)}
            </div>
          )}
        </div>
      )}

      {artifacts && <div className="muted" style={{ marginTop: 10 }}>artifacts written to <code>{artifacts.workdir}</code></div>}

      <RawLog lines={log} />
    </div>
  )
}

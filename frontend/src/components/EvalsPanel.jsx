import { useScenario } from '../useScenario'
import { Badge, ErrorNote, RawLog, RunBar } from './Shared'

const pct = (x) => `${(x * 100).toFixed(1)}%`

function configLine(e) {
  const s = e.summary
  return `${e.name.padEnd(12)} success ${pct(s.success)} [${pct(s.success_ci[0])},${pct(s.success_ci[1])}]  ` +
    `step_acc ${s.step_acc.toFixed(2)}  efficiency ${s.efficiency.toFixed(2)}  ` +
    `cost/run $${s.cost_per_run.toFixed(5)}  escalated ${Math.round(s.escalation_rate * 100)}%`
}

function gateLines(e) {
  const lines = [`GATE v1-baseline -> ${e.candidate}: ${e.passed ? 'PASS' : 'FAIL'}   cost ${e.cost_change >= 0 ? '+' : ''}${Math.round(e.cost_change * 100)}%`]
  e.reasons.forEach((r) => lines.push(`  - ${r}`))
  e.warnings.forEach((w) => lines.push(`  ~ ${w}`))
  return lines
}

export default function EvalsPanel() {
  const { events, status, error, run } = useScenario('evals')
  const configs = events.filter((e) => e.type === 'config')
  const gates = events.filter((e) => e.type === 'gate')
  const log = [...configs.map(configLine), ...gates.flatMap(gateLines)]

  return (
    <div className="panel">
      <RunBar
        title="Trajectory evals + regression gate"
        subtitle="v1-baseline vs. two candidates: v2-cost-cut, v3-routed"
        status={status}
        onRun={run}
      />
      <ErrorNote message={error} />
      {configs.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>config</th><th className="num">success</th><th className="num">95% CI</th>
              <th className="num">step acc</th><th className="num">efficiency</th>
              <th className="num">cost/run</th><th className="num">escalated</th>
            </tr>
          </thead>
          <tbody>
            {configs.map((e) => (
              <tr key={e.name}>
                <td>{e.name}</td>
                <td className="num">{pct(e.summary.success)}</td>
                <td className="num">[{pct(e.summary.success_ci[0])}, {pct(e.summary.success_ci[1])}]</td>
                <td className="num">{e.summary.step_acc.toFixed(2)}</td>
                <td className="num">{e.summary.efficiency.toFixed(2)}</td>
                <td className="num">${e.summary.cost_per_run.toFixed(5)}</td>
                <td className="num">{Math.round(e.summary.escalation_rate * 100)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {gates.map((g) => (
        <div key={g.candidate} className="chip" style={{ display: 'block', marginTop: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: g.reasons.length || g.warnings.length ? 8 : 0 }}>
            <span><strong>v1-baseline → {g.candidate}</strong></span>
            <span>
              <Badge kind={g.passed ? 'ok' : 'fail'}>{g.passed ? 'PASS' : 'FAIL'}</Badge>{' '}
              <span className="muted">cost {g.cost_change >= 0 ? '+' : ''}{Math.round(g.cost_change * 100)}%</span>
            </span>
          </div>
          {g.reasons.map((r, i) => <div key={i} className="muted">– {r}</div>)}
          {g.warnings.map((w, i) => <div key={i} className="muted">~ {w}</div>)}
        </div>
      ))}
      <RawLog lines={log} />
    </div>
  )
}

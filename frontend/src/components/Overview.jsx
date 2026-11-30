const LAYERS = [
  {
    name: 'Runtime',
    what: 'Cascade model routing with flag overrides; guarded semantic cache (similarity AND exact number/entity match); durable async execution on a SQLite step journal (crash, resume, exactly-once); bounded concurrency.',
    where: 'arkit/runtime/, arkit/agent.py',
  },
  {
    name: 'Evals',
    what: 'Synthetic tasks with gold trajectories; trajectory metrics (tool sequence, tool+argument accuracy, efficiency, cost); statistical regression gate (paired bootstrap CI, per-task-type checks, cost rule).',
    where: 'arkit/evals/',
  },
  {
    name: 'Monitor',
    what: 'Trace store; label-free drift detection (mix-adjusted rates and distributions); incident loop (triage queue, flag mitigation, recovery check, canary-gated release, promotion of failures into the regression set).',
    where: 'arkit/monitor/',
  },
]

export default function Overview() {
  return (
    <div className="panel">
      <h2 style={{ marginTop: 0 }}>arkit: agent reliability, end to end</h2>
      <p className="muted">
        A dependency-free reference for the three layers that make agents trustworthy in
        production, wired around one reference agent (plan → tools → verify → retry). This
        dashboard streams the same five scenarios as <code>python -m arkit.demo</code>, live.
      </p>
      <table className="layer-table">
        <thead>
          <tr><th>Layer</th><th>What's implemented</th><th>Where</th></tr>
        </thead>
        <tbody>
          {LAYERS.map((l) => (
            <tr key={l.name}>
              <td><strong>{l.name}</strong></td>
              <td>{l.what}</td>
              <td><code>{l.where}</code></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="callout" style={{ marginTop: 16, marginBottom: 0 }}>
        <strong>Read this before trusting any number:</strong> every model call below is
        simulated by <code>MockLLM</code>, which corrupts gold answers with tier-dependent
        probability. This demonstrates that the surrounding machinery (gate, journal, cache
        guard, drift detector, incident loop) behaves correctly — it says nothing about how any
        real model would perform.
      </div>
    </div>
  )
}

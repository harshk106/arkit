import { useScenario } from '../useScenario'
import { ErrorNote, RawLog, RunBar } from './Shared'

function lineFor(e) {
  return `concurrency ${String(e.concurrency).padStart(2)}: ${e.wall_seconds.toFixed(2)}s wall, max in-flight model calls ${e.max_inflight}`
}

export default function AsyncPanel() {
  const { events, status, error, run } = useScenario('async')
  const maxWall = Math.max(0.01, ...events.map((e) => e.wall_seconds))

  return (
    <div className="panel">
      <RunBar
        title="Bounded async concurrency"
        subtitle="Same 40 tasks, run at concurrency 1 vs. 16"
        status={status}
        onRun={run}
      />
      <ErrorNote message={error} />
      {events.length > 0 && (
        <div className="bars">
          {events.map((e) => (
            <div key={e.concurrency} className="bar-row">
              <div className="bar-label">concurrency {e.concurrency}</div>
              <div className="bar-track">
                <div className="bar-fill" style={{ width: `${(e.wall_seconds / maxWall) * 100}%` }} />
              </div>
              <div className="bar-value">{e.wall_seconds.toFixed(2)}s · {e.max_inflight} in-flight</div>
            </div>
          ))}
        </div>
      )}
      <RawLog lines={events.map(lineFor)} />
    </div>
  )
}

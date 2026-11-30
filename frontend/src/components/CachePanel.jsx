import { useScenario } from '../useScenario'
import { Badge, ErrorNote, RawLog, RunBar } from './Shared'

const EXPECT = {
  'same question, new casing/punctuation': { wantHit: true, note: 'same meaning, different wording — should hit' },
  '12 seats instead of 10': { wantHit: false, note: 'number changed — guard must refuse the near-duplicate' },
  'enterprise instead of pro': { wantHit: false, note: 'entity changed — guard must refuse the near-duplicate' },
}

function lineFor(e, i) {
  if (i === 0) return `same question, new casing/punctuation -> ${e.hit}`
  if (i === 1) return `12 seats instead of 10                 -> ${e.hit} (guard blocked ${e.guard_blocks} near-duplicate with different numbers)`
  return `enterprise instead of pro              -> ${e.hit} (guard blocks so far: ${e.guard_blocks})`
}

export default function CachePanel() {
  const { events, status, error, run } = useScenario('cache')

  return (
    <div className="panel">
      <RunBar
        title="Guarded semantic cache"
        subtitle="Similarity alone is unsafe: a cache hit also requires identical numbers/entities"
        status={status}
        onRun={run}
      />
      <ErrorNote message={error} />
      <div>
        {events.map((e) => {
          const expect = EXPECT[e.label] ?? {}
          const correct = expect.wantHit === undefined ? true : expect.wantHit === e.hit
          return (
            <div key={e.label} className="chip" style={{ display: 'flex', width: '100%' }}>
              <Badge kind={correct ? (e.hit ? 'ok' : 'info') : 'fail'}>{e.hit ? 'cache hit' : 'refused'}</Badge>
              <span>{e.label}</span>
              <span className="muted" style={{ marginLeft: 'auto' }}>{expect.note} · guard_blocks={e.guard_blocks}</span>
            </div>
          )
        })}
      </div>
      <RawLog lines={events.map(lineFor)} />
    </div>
  )
}

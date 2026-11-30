import { useScenario } from '../useScenario'
import { ErrorNote, RawLog, RunBar } from './Shared'

function lineFor(e) {
  if (e.type === 'crash') return `process died: ${e.message}; model calls so far: ${e.model_calls}`
  if (e.type === 'recovered') return `after restart: replayed ${e.replayed_steps} journaled events, made ${e.new_calls} new model calls ` +
    `(an uninterrupted run makes ${e.uninterrupted_calls})\nanswer after recovery == uninterrupted run: ${e.match} (${e.answer})`
  return `re-submitting finished run-1 makes ${e.new_calls} new calls (exactly-once): ${e.match}`
}

function Step({ title, body, last }) {
  return (
    <div className="step">
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
        <div className="step-dot" />
        {!last && <div className="step-line" />}
      </div>
      <div className="step-body">
        <div className="step-title">{title}</div>
        <div className="muted">{body}</div>
      </div>
    </div>
  )
}

export default function DurablePanel() {
  const { events, status, error, run } = useScenario('durable')
  const crash = events.find((e) => e.type === 'crash')
  const recovered = events.find((e) => e.type === 'recovered')
  const once = events.find((e) => e.type === 'exactly_once')

  return (
    <div className="panel">
      <RunBar
        title="Durable execution"
        subtitle="Crash mid-run on a SQLite step journal, resume, no repeated model calls"
        status={status}
        onRun={run}
      />
      <ErrorNote message={error} />
      {crash && (
        <div className="steps">
          <Step title="1. Process dies mid-run" body={`${crash.message} — ${crash.model_calls} model call(s) made before the crash`} />
          <Step
            title="2. Restart, replay from the journal"
            body={recovered
              ? `Replayed ${recovered.replayed_steps} journaled step(s) for free; made ${recovered.new_calls} new model call(s) ` +
                `(an uninterrupted run makes ${recovered.uninterrupted_calls}). Answer matches an uninterrupted run: ${recovered.match ? 'yes' : 'no'} (${recovered.answer}).`
              : '…'}
          />
          <Step
            title="3. Resubmit the finished run (exactly-once)"
            body={once ? `${once.new_calls} new model calls made; answer still matches: ${once.match ? 'yes' : 'no'}` : '…'}
            last
          />
        </div>
      )}
      <RawLog lines={events.map(lineFor)} />
    </div>
  )
}

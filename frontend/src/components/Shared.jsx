export function Badge({ kind, children }) {
  return <span className={`badge ${kind}`}>{children}</span>
}

export function RunBar({ title, subtitle, status, onRun }) {
  return (
    <div className="panel-head">
      <div>
        <h2 style={{ margin: 0 }}>{title}</h2>
        {subtitle && <div className="muted">{subtitle}</div>}
      </div>
      <button className="btn" onClick={onRun} disabled={status === 'running'}>
        {status === 'running' ? 'Running…' : status === 'done' ? 'Run again' : 'Run'}
      </button>
    </div>
  )
}

export function RawLog({ lines }) {
  if (!lines.length) return null
  return <div className="log">{lines.join('\n')}</div>
}

export function ErrorNote({ message }) {
  if (!message) return null
  return <div className="callout" style={{ borderLeftColor: 'var(--fail)' }}>Error: {message}</div>
}

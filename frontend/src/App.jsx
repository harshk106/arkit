import { useState } from 'react'
import AsyncPanel from './components/AsyncPanel'
import CachePanel from './components/CachePanel'
import DurablePanel from './components/DurablePanel'
import EvalsPanel from './components/EvalsPanel'
import Overview from './components/Overview'
import ProdPanel from './components/ProdPanel'

const TABS = [
  { id: 'overview', label: 'Overview', Panel: Overview },
  { id: 'evals', label: 'Evals & Gate', Panel: EvalsPanel },
  { id: 'durable', label: 'Durable Execution', Panel: DurablePanel },
  { id: 'cache', label: 'Semantic Cache', Panel: CachePanel },
  { id: 'async', label: 'Concurrency', Panel: AsyncPanel },
  { id: 'prod', label: 'Production Monitor', Panel: ProdPanel },
]

export default function App() {
  const [active, setActive] = useState('overview')
  const Active = TABS.find((t) => t.id === active).Panel

  return (
    <>
      <h1 style={{ marginBottom: 4 }}>arkit dashboard</h1>
      <p className="muted" style={{ marginTop: 0, marginBottom: 20 }}>
        Agent reliability, end to end — live, streamed from the same simulation that powers <code>python -m arkit.demo</code>.
      </p>
      <nav className="tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            className={`tab ${active === t.id ? 'active' : ''}`}
            onClick={() => setActive(t.id)}
          >
            {t.label}
          </button>
        ))}
      </nav>
      <Active />
      <footer>arkit — all numbers are simulated. See the Overview tab before trusting any of them.</footer>
    </>
  )
}

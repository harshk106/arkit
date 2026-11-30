import { useCallback, useEffect, useRef, useState } from 'react'

// Opens an EventSource against /api/{name}/stream, accumulates events, and reports a
// status that the panel components render against. Every scenario generator ends with
// {type: "complete"} or {type: "error", message}, so we always get an explicit terminal
// signal instead of guessing from the connection closing.
export function useScenario(name) {
  const [events, setEvents] = useState([])
  const [status, setStatus] = useState('idle') // idle | running | done | error
  const [error, setError] = useState(null)
  const sourceRef = useRef(null)

  const run = useCallback(() => {
    sourceRef.current?.close()
    setEvents([])
    setError(null)
    setStatus('running')
    const es = new EventSource(`/api/${name}/stream`)
    sourceRef.current = es
    es.onmessage = (msg) => {
      const e = JSON.parse(msg.data)
      if (e.type === 'complete') {
        setStatus('done')
        es.close()
      } else if (e.type === 'error') {
        setError(e.message)
        setStatus('error')
        es.close()
      } else {
        setEvents((prev) => [...prev, e])
      }
    }
    es.onerror = () => {
      // only a real failure if we never got a terminal event (status is still 'running')
      setStatus((s) => (s === 'running' ? 'error' : s))
      es.close()
    }
  }, [name])

  useEffect(() => () => sourceRef.current?.close(), [])

  return { events, status, error, run }
}

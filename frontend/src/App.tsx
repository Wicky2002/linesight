import { useEffect, useState } from 'react'
import { firebaseReady } from './firebase'

type Health = { status: string; service: string; version: string }

export default function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetch('/api/health')
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        return r.json() as Promise<Health>
      })
      .then(setHealth)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
  }, [])

  return (
    <main style={{ maxWidth: 640, margin: '4rem auto', fontFamily: 'system-ui, sans-serif', padding: '0 1rem' }}>
      <h1>LineSight</h1>
      <p>AI helper for garment factories: time studies, line planning, quality and measurement.</p>

      <h2>Backend</h2>
      {health && (
        <p data-testid="health-ok">
          ✅ {health.service} is <strong>{health.status}</strong> (v{health.version})
        </p>
      )}
      {error && (
        <p data-testid="health-error">
          ❌ Can't reach the backend ({error}). Start it with <code>scripts/dev</code> or <code>make backend</code>.
        </p>
      )}
      {!health && !error && <p>Checking…</p>}

      <h2>Firebase</h2>
      <p>{firebaseReady ? '✅ Firebase config loaded' : '⚠️ No Firebase config yet: copy frontend/.env.example to frontend/.env'}</p>
    </main>
  )
}

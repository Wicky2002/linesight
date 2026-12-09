import { useEffect, useState } from 'react'
import { apiFetch, errorMessage, mockMode } from '../api/client'
import { firebaseReady } from '../firebase'
import { Card, PageHeader, Pill } from '../components/ui'

type Health = { status: string; service: string; version: string }

export function SystemPage() {
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    apiFetch<Health>('/health')
      .then(setHealth)
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [])

  return (
    <>
      <PageHeader title="System status" subtitle="Is everything connected?" />
      <Card title="Backend">
        {health && (
          <p data-testid="health-ok">
            <Pill tone="pass">OK</Pill> {health.service} v{health.version}
          </p>
        )}
        {error && (
          <p data-testid="health-error">
            <Pill tone="fail">Down</Pill> Can't reach the backend ({error}). Start it with <code>.\scripts\dev.ps1</code>.
          </p>
        )}
        {!health && !error && <p className="muted">Checking…</p>}
      </Card>
      <Card title="Firebase">
        <p>{firebaseReady ? <Pill tone="pass">Config loaded</Pill> : <Pill tone="check">No config: demo login is on</Pill>}</p>
      </Card>
      <Card title="Sample data">
        <p>
          <code>VITE_USE_MOCKS={mockMode()}</code>. Screens fall back to <code>docs/api-examples/</code> when an endpoint is missing.
        </p>
      </Card>
    </>
  )
}

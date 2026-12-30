import { useTr } from '../i18n'
import { useEffect, useState } from 'react'
import { apiFetch, errorMessage, mockMode } from '../api/client'
import { firebaseReady } from '../firebase'
import { Card, PageHeader, Pill } from '../components/ui'

type Health = { status: string; service: string; version: string }

export function SystemPage() {
  const tr = useTr()
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    apiFetch<Health>('/health')
      .then(setHealth)
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [])

  return (
    <>
      <PageHeader title={tr('System status')} subtitle={tr('Is everything connected?')} />
      <Card title={tr('Backend')}>
        {health && (
          <p data-testid="health-ok">
            <Pill tone="pass">{tr('OK')}</Pill> {health.service} v{health.version}
          </p>
        )}
        {error && (
          <p data-testid="health-error">
            <Pill tone="fail">{tr('Down')}</Pill>{' '}{tr("Can't reach the backend ({error}). Start it with", { error })}{' '}<code>.\scripts\dev.ps1</code>.
          </p>
        )}
        {!health && !error && <p className="muted">{tr('Checking…')}</p>}
      </Card>
      <Card title={tr('Firebase')}>
        <p>{firebaseReady ? <Pill tone="pass">{tr('Config loaded')}</Pill> : <Pill tone="check">{tr('No config: demo login is on')}</Pill>}</p>
      </Card>
      <Card title={tr('Sample data')}>
        <p>
          <code>VITE_USE_MOCKS={mockMode()}</code>{tr('. Screens fall back to')}{' '}<code>docs/api-examples/</code>{' '}{tr('when an endpoint is missing.')}</p>
      </Card>
    </>
  )
}

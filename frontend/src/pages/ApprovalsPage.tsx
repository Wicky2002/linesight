import { dateLocale, useTr } from '../i18n'
import { useCallback, useEffect, useState } from 'react'
import { errorMessage, type Source } from '../api/client'
import { Card, ErrorNote, PageHeader, Pill, SourceBadge } from '../components/ui'
import { KIND_LABELS, actionLabel, actorLabel, decideApproval, listApprovals, listAudit, type Approval, type AuditEntry } from '../modules/workflows'

export function ApprovalsPage() {
  const tr = useTr()
  const [view, setView] = useState<'pending' | 'all'>('pending')
  const [approvals, setApprovals] = useState<Approval[]>([])
  const [source, setSource] = useState<Source | null>(null)
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [audit, setAudit] = useState<AuditEntry[]>([])
  const [auditSource, setAuditSource] = useState<Source | null>(null)

  const load = useCallback(() => {
    listApprovals(view)
      .then((r) => {
        setApprovals(r.data)
        setSource(r.source)
      })
      .catch((e: unknown) => setError(errorMessage(e)))
    listAudit(30)
      .then((r) => {
        setAudit(r.data)
        setAuditSource(r.source)
      })
      .catch(() => setAudit([]))
  }, [view])
  useEffect(load, [load])

  async function decide(ap: Approval, decision: 'approve' | 'reject') {
    setBusy(ap.id)
    setError(null)
    try {
      const r = await decideApproval(ap, decision, notes[ap.id] ?? '')
      setApprovals((list) => (view === 'pending' ? list.filter((a) => a.id !== ap.id) : list.map((a) => (a.id === ap.id ? r.data : a))))
      if (r.source === 'api') load()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <PageHeader
        title={tr('Approvals')}
        subtitle={tr('Holding a batch, emailing a buyer or moving workers waits here for a yes or no.')}
        actions={
          <div className="row">
            <button className={`btn btn-sm ${view === 'pending' ? 'btn-primary' : ''}`} onClick={() => setView('pending')}>{tr('Waiting')}</button>
            <button className={`btn btn-sm ${view === 'all' ? 'btn-primary' : ''}`} onClick={() => setView('all')}>{tr('All')}</button>
          </div>
        }
      />
      <ErrorNote error={error} />

      <Card title={view === 'pending' ? tr('Waiting for you ({n})', { n: approvals.length }) : tr('All approvals')} aside={<SourceBadge source={source} />}>
        {approvals.length === 0 ? (
          <p className="empty">{view === 'pending' ? tr('Nothing is waiting. 🎉') : tr('No approvals yet.')}</p>
        ) : (
          <ul className="steps">
            {approvals.map((ap) => (
              <li key={ap.id}>
                <div className="row">
                  <Pill tone="info">{tr(KIND_LABELS[ap.kind] ?? ap.kind)}</Pill>
                  <strong>{ap.target}</strong>
                  <span className="spacer" />
                  <ApprovalStatus status={ap.status} />
                </div>
                <span>{ap.summary}</span>
                {typeof ap.details?.message === 'string' && <span className="small muted">{tr('Message: “{message}”', { message: ap.details.message })}</span>}
                <span className="small muted">{tr('Asked by {x} · {x2}{x3}', { x: actorLabel({ actor: ap.requested_by }), x2: new Date(ap.created_at).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }), x3: ap.decided_by ? ` ${tr('· decided by {decided_by}', { decided_by: ap.decided_by })}` : '' })}</span>
                {ap.outcome && Object.keys(ap.outcome).length > 0 && <span className="small">{tr('Done: {x}', { x: JSON.stringify(ap.outcome) })}</span>}
                {ap.status === 'pending' && (
                  <div className="row" style={{ marginTop: '0.35rem' }}>
                    <input
                      placeholder={tr('Note (optional)')}
                      maxLength={300}
                      style={{ flex: 1, minWidth: 180 }}
                      value={notes[ap.id] ?? ''}
                      onChange={(e) => setNotes({ ...notes, [ap.id]: e.target.value })}
                    />
                    <button className="btn btn-success" disabled={busy === ap.id} onClick={() => void decide(ap, 'approve')}>{tr('Approve')}</button>
                    <button className="btn btn-danger" disabled={busy === ap.id} onClick={() => void decide(ap, 'reject')}>{tr('Reject')}</button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title={tr('Audit log')} aside={<SourceBadge source={auditSource} />}>
        <p className="muted small" style={{ marginTop: 0 }}>{tr('Every AI result, approval and agent action, newest first.')}</p>
        {audit.length === 0 ? (
          <p className="muted small">{tr('Nothing logged yet.')}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{tr('When')}</th>
                  <th>{tr('Who')}</th>
                  <th>{tr('What')}</th>
                  <th>{tr('About')}</th>
                  <th>{tr('Model')}</th>
                </tr>
              </thead>
              <tbody>
                {audit.map((a) => (
                  <tr key={a.id}>
                    <td className="small nowrap" title={new Date(a.created_at).toLocaleString(dateLocale())}>
                      {new Date(a.created_at).toLocaleString(dateLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}
                    </td>
                    <td className="small">{actorLabel(a)}</td>
                    <td className="small" title={a.action}>
                      {actionLabel(a.action)}
                    </td>
                    <td className="small">{a.target}</td>
                    <td className="small muted">
                      {a.model ?? '—'}
                      {a.confidence != null ? ` · ${Math.round(a.confidence * 100)}%` : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  )
}

function ApprovalStatus({ status }: { status: Approval['status'] }) {
  const tr = useTr()
  if (status === 'approved') return <Pill tone="pass">{tr('Approved')}</Pill>
  if (status === 'rejected') return <Pill tone="fail">{tr('Rejected')}</Pill>
  return <Pill tone="check">{tr('Waiting')}</Pill>
}

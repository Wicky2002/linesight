import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { errorMessage } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { canOpen } from '../nav'
import { Card, ErrorNote, HBars, PageHeader, Pill, Stat } from '../components/ui'
import { pct } from '../components/helpers'
import { factoryDay, loadDashboard, type DashboardSources, type DashboardSummary, type LineSummary } from '../modules/dashboard'
import { findCauses, type CauseReport } from '../modules/production'

const REFRESH_MS = 30_000
/** Same threshold as the design-doc example workflow ("defects above 3%"). */
const DEFECT_LIMIT = 3

const label = (s: string | null | undefined) => (s ? s.replace(/_/g, ' ') : '—')

export function DashboardPage() {
  const { user } = useAuth()
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState<DashboardSummary | null>(null)
  const [sources, setSources] = useState<DashboardSources | null>(null)
  const [error, setError] = useState<string | null>(null)
  const date = factoryDay(offset)

  const load = useCallback(() => {
    loadDashboard(date)
      .then((r) => {
        setData(r.data)
        setSources(r.sources)
        setError(null)
      })
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [date])

  useEffect(() => {
    load()
    const t = setInterval(load, REFRESH_MS)
    return () => clearInterval(t)
  }, [load])

  const lines = data?.lines ?? []
  const inspected = lines.reduce((s, l) => s + l.inspections, 0)
  const failed = lines.reduce((s, l) => s + l.failed, 0)
  const defectRate = inspected ? (failed / inspected) * 100 : null
  const output = lines.reduce((s, l) => s + (l.pieces_per_hour ?? 0), 0)
  const target = lines.reduce((s, l) => s + (l.target_per_hour ?? 0), 0)
  const worst = [...lines].sort((a, b) => (a.efficiency ?? 1) - (b.efficiency ?? 1))[0]
  const batchLines = lines.filter((l) => l.batch_pass_rate !== null && l.batches > 0)
  const batchRate = batchLines.length
    ? batchLines.reduce((s, l) => s + (l.batch_pass_rate ?? 0) * l.batches, 0) / batchLines.reduce((s, l) => s + l.batches, 0)
    : null
  const failedBatches = lines.flatMap((l) => l.batches_failed)

  const planned = lines.some((l) => l.output_source === 'plan')
  const canAsk = ['manager', 'admin', 'supervisor', 'engineer'].includes(user?.role ?? '') && Boolean(sources?.production)
  const sample = (real: boolean | undefined): ReactNode => (real ? null : <Pill tone="check">sample</Pill>)

  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle={`${offset === 0 ? 'Today' : 'Yesterday'} · ${date}${data ? ` · updated ${new Date(data.updated_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}`}
        actions={
          <div className="row">
            <button className={`btn btn-sm ${offset === 0 ? 'btn-primary' : ''}`} onClick={() => setOffset(0)}>
              Today
            </button>
            <button className={`btn btn-sm ${offset === -1 ? 'btn-primary' : ''}`} onClick={() => setOffset(-1)}>
              Yesterday
            </button>
            <button className="btn btn-sm btn-ghost" onClick={load} title="Refreshes every 30 seconds">
              ↻
            </button>
          </div>
        }
      />
      <ErrorNote error={error} />

      {sources?.quality && inspected === 0 && offset === 0 && (
        <p className="notice" style={{ marginBottom: '1rem' }}>
          No quality checks yet today.{' '}
          <button className="btn btn-sm" onClick={() => setOffset(-1)}>
            Show yesterday
          </button>
        </p>
      )}

      <div className="stats">
        <Stat
          label={planned ? 'Planned output' : 'Output (counted)'}
          value={target ? `${output.toFixed(0)} / hr` : '—'}
          hint={
            <>
              target {target} / hr{planned ? ' · from the approved line plans' : ' · average of the hours recorded'}{' '}
              {sample(sources?.production)}
            </>
          }
          tone={target && output < target * 0.8 ? 'check' : undefined}
        />
        <Stat
          label="Biggest bottleneck"
          value={worst?.bottleneck_operation ?? '—'}
          hint={<>{worst ? `${worst.name} · ${pct(worst.efficiency ?? 0, 0)} efficient` : ''} {sample(sources?.production)}</>}
        />
        <Stat
          label="Defect rate"
          value={defectRate === null ? '—' : `${defectRate.toFixed(1)}%`}
          tone={defectRate !== null && defectRate > DEFECT_LIMIT ? 'fail' : 'pass'}
          hint={<>{failed} failed of {inspected} checked {sample(sources?.quality)}</>}
        />
        <Stat
          label="Final check pass rate"
          value={batchRate === null ? '—' : `${batchRate.toFixed(0)}%`}
          tone={failedBatches.length ? 'fail' : 'pass'}
          hint={<>{failedBatches.length ? `failed: ${failedBatches.join(', ')}` : 'no failed batches'} {sample(sources?.production)}</>}
        />
        <Stat
          label="Waiting for approval"
          value={data?.pending_approvals ?? '—'}
          tone={data?.pending_approvals ? 'check' : undefined}
          hint={
            <>
              {canOpen(user?.role ?? null, '/approvals') ? <Link to="/approvals">Open approvals →</Link> : 'managers decide'} {sample(sources?.approvals)}
            </>
          }
        />
      </div>

      <div className="grid grid-2">
        {lines.map((l) => (
          <Card
            key={l.line_id}
            title={l.name}
            aside={
              l.defect_rate !== null && l.defect_rate > DEFECT_LIMIT ? <Pill tone="fail">Defects above {DEFECT_LIMIT}%</Pill> : <Pill tone="pass">On track</Pill>
            }
          >
            <HBars
              unit=" / hr"
              max={Math.max(l.target_per_hour ?? 0, l.pieces_per_hour ?? 0) * 1.15 || 1}
              target={l.target_per_hour ?? undefined}
              targetLabel="Target"
              bars={[{ label: 'Output', value: l.pieces_per_hour ?? 0, highlight: (l.pieces_per_hour ?? 0) < (l.target_per_hour ?? 0) * 0.8 }]}
            />
            <table style={{ marginTop: '0.5rem' }}>
              <tbody>
                {l.output_source === 'counter' && (
                  <tr>
                    <th>Counted</th>
                    <td>
                      {l.pieces_today} pieces in {l.hours_counted} h <span className="muted small">· plan {l.planned_pieces_per_hour ?? '—'} / hr</span>
                    </td>
                  </tr>
                )}
                <tr>
                  <th>Bottleneck</th>
                  <td>{l.bottleneck_operation ?? '—'}</td>
                </tr>
                <tr>
                  <th>Defect rate</th>
                  <td>
                    {l.defect_rate === null ? '—' : `${l.defect_rate}%`} <span className="muted small">({l.failed} of {l.inspections})</span>
                  </td>
                </tr>
                <tr>
                  <th>Top defect</th>
                  <td>
                    {label(l.top_defect)}
                    {l.top_defect_operation ? <span className="muted small"> · at {l.top_defect_operation}</span> : null}
                  </td>
                </tr>
                <tr>
                  <th>Final check</th>
                  <td>
                    {l.batch_pass_rate === null ? '—' : `${l.batch_pass_rate.toFixed(0)}% pass`}
                    <span className="muted small"> · {l.batches} batch(es)</span>
                    {l.batches_failed.length > 0 && <span className="small"> · failed {l.batches_failed.join(', ')}</span>}
                  </td>
                </tr>
              </tbody>
            </table>
            {canAsk && l.failed > 0 && <WhyPanel line={l} date={date} />}
          </Card>
        ))}
      </div>

      {sources && !(sources.quality && sources.approvals && sources.production) && (
        <p className="muted small">
          Tiles marked <Pill tone="check">sample</Pill> use sample numbers until <code>GET /dashboard/summary</code> (or the line-planning and
          batch endpoints) exist. Defects and approvals come from the live API when it's running.
        </p>
      )}
    </>
  )
}

/** The cause finder: quality -> time study -> line plan -> maintenance, for the step with most failures. */
function WhyPanel({ line, date }: { line: LineSummary; date: string }) {
  const [report, setReport] = useState<CauseReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function ask() {
    setBusy(true)
    setError(null)
    try {
      setReport(await findCauses(line.line_id, date))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  if (!report) {
    return (
      <div style={{ marginTop: '0.75rem' }}>
        <button className="btn btn-sm" onClick={() => void ask()} disabled={busy}>
          {busy ? 'Looking…' : 'Why the defects?'}
        </button>
        <ErrorNote error={error} />
      </div>
    )
  }
  const top = report.causes[0]
  return (
    <div className="why" style={{ marginTop: '0.75rem' }}>
      <p style={{ margin: 0 }}>
        <strong>{top ? top.title : report.summary}</strong>
      </p>
      {top && <p className="small" style={{ margin: '0.25rem 0' }}>Next: {top.suggestion}</p>}
      <ul className="small muted" style={{ margin: '0.25rem 0 0', paddingLeft: '1.1rem' }}>
        {report.evidence.map((e, i) => (
          <li key={i}>
            <strong>{e.source.replace(/_/g, ' ')}:</strong> {e.text}
          </li>
        ))}
      </ul>
      {report.causes.length > 1 && (
        <p className="small muted" style={{ marginBottom: 0 }}>
          Also possible: {report.causes.slice(1).map((c) => c.title).join('; ')}.
        </p>
      )}
    </div>
  )
}

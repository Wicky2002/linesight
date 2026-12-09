import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { errorMessage, type Source } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { Card, ErrorNote, PageHeader, Pill, SourceBadge, Spinner, Stat } from '../components/ui'
import { ChartCard, ColumnChart } from '../components/charts'
import { dayLabel } from '../components/chartMath'
import {
  EXAMPLE_REQUESTS,
  TOOL_LABELS,
  WorkflowRejected,
  draftWorkflow,
  listRuns,
  listWorkflows,
  runWorkflow,
  setWorkflowStatus,
  summaryLines,
  replayWorkflow,
  testWorkflow,
  type DryRun,
  type Replay,
  type Workflow,
  type WorkflowRun,
} from '../modules/workflows'

export function WorkflowsPage() {
  const { user } = useAuth()
  const canEdit = user?.role === 'manager' || user?.role === 'admin'

  const [request, setRequest] = useState('')
  const [workflows, setWorkflows] = useState<Workflow[]>([])
  const [listSource, setListSource] = useState<Source | null>(null)
  const [selected, setSelected] = useState<Workflow | null>(null)
  const [source, setSource] = useState<Source | null>(null)
  const [rejected, setRejected] = useState<WorkflowRejected | null>(null)
  const [dryRun, setDryRun] = useState<DryRun | null>(null)
  const [replay, setReplay] = useState<Replay | null>(null)
  const [run, setRun] = useState<WorkflowRun | null>(null)
  const [runs, setRuns] = useState<WorkflowRun[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(() => {
    listWorkflows()
      .then((r) => {
        setWorkflows(r.data)
        setListSource(r.source)
      })
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [])
  useEffect(refresh, [refresh])

  useEffect(() => {
    if (!selected) return
    let live = true
    listRuns(selected.id)
      .then((r) => live && setRuns(r.data))
      .catch(() => live && setRuns([]))
    return () => {
      live = false
    }
  }, [selected, run])

  async function act<T>(label: string, fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(label)
    setError(null)
    try {
      return await fn()
    } catch (err) {
      setError(errorMessage(err))
      return undefined
    } finally {
      setBusy(null)
    }
  }

  function select(wf: Workflow, src: Source | null = listSource) {
    setSelected(wf)
    setSource(src)
    setDryRun(null)
    setReplay(null)
    setRun(null)
    setRejected(null)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    setRejected(null)
    setBusy('draft')
    setError(null)
    try {
      const r = await draftWorkflow(request)
      select(r.data, r.source)
      if (r.source === 'api') refresh()
    } catch (err) {
      if (err instanceof WorkflowRejected) {
        setRejected(err)
        setSelected(null)
      } else setError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  async function test() {
    if (!selected) return
    const r = await act('test', () => testWorkflow(selected.id))
    if (r) setDryRun(r.data)
  }

  async function runReplay() {
    if (!selected) return
    const r = await act('replay', () => replayWorkflow(selected.id, 30))
    if (r) setReplay(r)
  }

  async function toggle() {
    if (!selected) return
    const r = await act('status', () => setWorkflowStatus(selected, selected.status === 'active' ? 'paused' : 'active'))
    if (r) {
      setSelected(r.data)
      setWorkflows((ws) => ws.map((w) => (w.id === r.data.id ? r.data : w)))
    }
  }

  async function runNow() {
    if (!selected) return
    const r = await act('run', () => runWorkflow(selected.id))
    if (r) setRun(r.data)
  }

  const spec = selected?.workflow

  return (
    <>
      <PageHeader title="Workflows" subtitle="Describe an automatic task in plain words. Review and test it before turning it on." />

      {canEdit && (
        <Card title="New workflow">
          <form className="form" onSubmit={submit}>
            <label>
              <span className="field-label">What should happen?</span>
              <textarea
                value={request}
                onChange={(e) => setRequest(e.target.value)}
                placeholder="If defects on a line go above 3%, alert the supervisor"
                maxLength={1000}
                required
              />
            </label>
            <div className="chips">
              <span className="muted small">Examples</span>
              {EXAMPLE_REQUESTS.map((ex) => (
                <button type="button" key={ex} className="chip" onClick={() => setRequest(ex)}>
                  {ex}
                </button>
              ))}
            </div>
            <div className="row">
              <button className="btn btn-primary" disabled={busy !== null || request.trim().length < 3}>
                {busy === 'draft' ? 'Drafting…' : 'Draft workflow'}
              </button>
              {busy === 'draft' && <Spinner label="Gemini is turning this into steps" />}
            </div>
          </form>
          {rejected && (
            <div className="error" style={{ marginTop: '0.75rem' }}>
              <strong>{rejected.message}</strong>
              {rejected.unsupported.length > 0 && (
                <ul style={{ margin: '0.25rem 0 0' }}>
                  {rejected.unsupported.map((u) => (
                    <li key={u}>{u}</li>
                  ))}
                </ul>
              )}
              <div className="small">LineSight can only read results, send reports and alerts, open tickets, and (with approval) email or hold a batch.</div>
            </div>
          )}
        </Card>
      )}

      <ErrorNote error={error} />

      <div className="grid grid-2">
        {selected && spec && (
          <Card
            title={spec.name}
            aside={
              <div className="row">
                <SourceBadge source={source} />
                <StatusPill status={selected.status} />
              </div>
            }
          >
            <p className="muted" style={{ marginTop: 0 }}>
              {spec.description}
            </p>
            <ol className="steps">
              {summaryLines(selected.summary).map((s, i) => (
                <li key={i}>
                  {s.label && <span className="step-kind">{s.label}</span>}
                  <span>{s.text}</span>
                </li>
              ))}
            </ol>
            <p className="small muted">
              You asked: “{selected.request}”. Actions: {spec.actions.map((a) => TOOL_LABELS[a.tool] ?? a.tool).join(', ')}.
            </p>
            {selected.warnings.length > 0 && <p className="notice">{selected.warnings.join(' ')}</p>}
            {canEdit && (
              <div className="row" style={{ marginTop: '0.75rem' }}>
                <button className="btn" onClick={() => void test()} disabled={busy !== null}>
                  {busy === 'test' ? 'Testing…' : "Test on yesterday's data"}
                </button>
                <button className="btn" onClick={() => void runReplay()} disabled={busy !== null} title="Dry run on each of the last 30 days">
                  {busy === 'replay' ? 'Replaying…' : 'Replay last 30 days'}
                </button>
                <button className={`btn ${selected.status === 'active' ? 'btn-danger' : 'btn-success'}`} onClick={() => void toggle()} disabled={busy !== null}>
                  {selected.status === 'active' ? 'Pause' : 'Turn on'}
                </button>
                <button className="btn" onClick={() => void runNow()} disabled={busy !== null}>
                  {busy === 'run' ? 'Running…' : 'Run now'}
                </button>
              </div>
            )}
          </Card>
        )}

        {dryRun && (
          <Card
            title="Test on yesterday's data"
            aside={
              <span className="muted small">
                {dryRun.date} · {dryRun.events_checked} events checked
              </span>
            }
          >
            <p className="explain" style={{ marginTop: 0 }}>
              {dryRun.summary} Nothing was sent.
            </p>
            {dryRun.fired.length > 0 && (
              <ul className="steps" style={{ marginTop: '0.75rem' }}>
                {dryRun.fired.map((f, i) => (
                  <li key={i}>
                    <span className="step-kind">
                      {new Date(f.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} · {f.line_id ?? 'all lines'}
                    </span>
                    <span>{f.reason}</span>
                    {f.actions?.map((a, j) => (
                      <span key={j} className="small muted">
                        → {TOOL_LABELS[a.tool] ?? a.tool}
                        {a.to ? ` to ${a.to}` : ''}
                        {a.needs_approval ? ' (waits for approval)' : ''}
                      </span>
                    ))}
                  </li>
                ))}
              </ul>
            )}
            <ReportTable report={dryRun.report} />
          </Card>
        )}

        {replay && <ReplayCard replay={replay} />}

        {run && (
          <Card title="Run result" aside={<RunStatus status={run.status} />}>
            <p style={{ marginTop: 0 }}>{run.summary ?? `Fired ${run.fired_count} time(s).`}</p>
            {run.stopped_reason && <p className="notice">{run.stopped_reason}</p>}
            {(run.tool_calls ?? []).length > 0 && (
              <ul className="steps">
                {run.tool_calls!.map((t, i) => (
                  <li key={i}>
                    <span className="step-kind">
                      {TOOL_LABELS[t.tool] ?? t.tool} · {t.status}
                    </span>
                    {typeof (t.args.summary ?? t.args.message) === 'string' && <span className="small">{String(t.args.summary ?? t.args.message)}</span>}
                  </li>
                ))}
              </ul>
            )}
            {(run.approval_ids ?? []).length > 0 && (
              <p className="small">
                {run.approval_ids!.length} action(s) wait for approval. <Link to="/approvals">Open approvals →</Link>
              </p>
            )}
          </Card>
        )}
      </div>

      {selected && runs.length > 0 && (
        <Card title="Recent runs">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Mode</th>
                  <th>Day checked</th>
                  <th className="num">Fired</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r, i) => (
                  <tr key={r.id ?? i}>
                    <td className="small">{new Date(r.created_at).toLocaleString()}</td>
                    <td>{r.mode === 'dry_run' ? 'Test' : 'Live'}</td>
                    <td>{r.date}</td>
                    <td className="num">{r.fired_count}</td>
                    <td>
                      <RunStatus status={r.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Card title="All workflows" aside={<SourceBadge source={listSource} />}>
        {workflows.length === 0 ? (
          <p className="empty">No workflows yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>What it does</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {workflows.map((w) => (
                  <tr key={w.id}>
                    <td>
                      <strong>{w.workflow.name}</strong>
                    </td>
                    <td className="small">{w.workflow.description}</td>
                    <td>
                      <StatusPill status={w.status} />
                    </td>
                    <td>
                      <button className="btn btn-sm" onClick={() => select(w)}>
                        Open
                      </button>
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

function ReplayCard({ replay }: { replay: Replay }) {
  const busyDays = replay.by_day.filter((d) => d.fired > 0)
  const days = replay.by_day.filter((d) => new Date(`${d.date}T00:00:00`).getDay() !== 0) // Sundays closed
  return (
    <ChartCard
      title={`Replay: last ${replay.days} days`}
      aside={
        <span className="muted small">
          {dayLabel(replay.from)} – {dayLabel(replay.to)}
        </span>
      }
      table={{ head: ['Day', 'Times fired'], rows: replay.by_day.map((d) => [dayLabel(d.date, true), d.had_data ? d.fired : 'no data']) }}
    >
      <div className="stats" style={{ marginBottom: '0.5rem' }}>
        <Stat label="Would have fired" value={replay.fired_total} unit="times" />
        <Stat label="Days it fired" value={replay.days_fired} unit={`of ${replay.days_with_data}`} hint="days with data" />
        <Stat label="Average per working day" value={replay.days_with_data ? (replay.fired_total / replay.days_with_data).toFixed(1) : '—'} />
      </div>
      <ColumnChart
        labels={days.map((d) => dayLabel(d.date))}
        fullLabels={days.map((d) => dayLabel(d.date, true))}
        series={[{ id: 'fired', name: 'Times fired', color: 'var(--series-1)', values: days.map((d) => (d.had_data ? d.fired : null)) }]}
        height={150}
        yMax={2}
        integer
      />
      <p className="small muted" style={{ margin: '0.25rem 0 0.75rem' }}>
        {replay.summary} Nothing was sent.
      </p>
      {busyDays.length > 0 && (
        <ul className="steps">
          {busyDays
            .slice(-8)
            .reverse()
            .map((d) => (
              <li key={d.date}>
                <span className="step-kind">
                  {dayLabel(d.date, true)} · {d.fired}×
                </span>
                <span>{d.items[0]?.reason}</span>
                {d.items.length > 1 && <span className="small muted">and {d.items.length - 1} more</span>}
              </li>
            ))}
        </ul>
      )}
    </ChartCard>
  )
}

function StatusPill({ status }: { status: Workflow['status'] }) {
  if (status === 'active') return <Pill tone="pass">On</Pill>
  if (status === 'paused') return <Pill>Paused</Pill>
  return <Pill tone="info">Draft</Pill>
}

const RUN_TONES: Record<string, 'pass' | 'check' | 'fail' | 'neutral'> = {
  done: 'pass',
  nothing_fired: 'neutral',
  waiting_approval: 'check',
  stopped_limit: 'fail',
  blocked_limit: 'fail',
}

function RunStatus({ status }: { status: string }) {
  return <Pill tone={RUN_TONES[status] ?? 'neutral'}>{status.replace(/_/g, ' ')}</Pill>
}

function ReportTable({ report }: { report: DryRun['report'] }) {
  const lines = Object.entries(report ?? {})
  if (lines.length === 0) return null
  return (
    <div className="table-wrap" style={{ marginTop: '0.75rem' }}>
      <table>
        <thead>
          <tr>
            <th>Line</th>
            <th className="num">Inspected</th>
            <th className="num">Defect rate</th>
            <th className="num">Batch pass rate</th>
            <th>Top defect</th>
          </tr>
        </thead>
        <tbody>
          {lines.map(([line, r]) => (
            <tr key={line}>
              <td>{line}</td>
              <td className="num">{r.inspections ?? '—'}</td>
              <td className="num">{r.defect_rate !== undefined ? `${r.defect_rate}%` : '—'}</td>
              <td className="num">{r.batch_pass_rate != null ? `${r.batch_pass_rate}%` : '—'}</td>
              <td className="small">{r.top_defect?.replace(/_/g, ' ') ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

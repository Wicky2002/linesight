import { dateLocale, useLang, useTr } from '../i18n'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { errorMessage, type Source } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { Card, ErrorNote, PageHeader, Pill, SourceBadge, Spinner, Stat } from '../components/ui'
import { ChartCard, ColumnChart } from '../components/charts'
import { dayLabel } from '../components/chartMath'
import { defectName } from '../modules/quality'
import { workflowSteps } from '../modules/workflowSteps'
import {
  EXAMPLE_REQUESTS,
  TOOL_LABELS,
  WorkflowRejected,
  draftWorkflow,
  listRuns,
  listWorkflows,
  runWorkflow,
  setWorkflowStatus,
  replayWorkflow,
  testWorkflow,
  type DryRun,
  type Replay,
  type Workflow,
  type WorkflowRun,
} from '../modules/workflows'

export function WorkflowsPage() {
  const tr = useTr()
  const lang = useLang()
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
      const r = await draftWorkflow(request, lang)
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
      <PageHeader title={tr('Workflows')} subtitle={tr('Describe an automatic task in plain words. Review and test it before turning it on.')} />

      {canEdit && (
        <Card title={tr('New workflow')}>
          <form className="form" onSubmit={submit}>
            <label>
              <span className="field-label">{tr('What should happen?')}</span>
              <textarea
                value={request}
                onChange={(e) => setRequest(e.target.value)}
                placeholder={tr('If defects on a line go above 3%, alert the supervisor')}
                maxLength={1000}
                required
              />
            </label>
            <div className="chips">
              <span className="muted small">{tr('Examples')}</span>
              {EXAMPLE_REQUESTS.map((en) => tr(en)).map((ex) => (
                <button type="button" key={ex} className="chip" onClick={() => setRequest(ex)}>
                  {ex}
                </button>
              ))}
            </div>
            <div className="row">
              <button className="btn btn-primary" disabled={busy !== null || request.trim().length < 3}>
                {busy === 'draft' ? tr('Drafting…') : tr('Draft workflow')}
              </button>
              {busy === 'draft' && <Spinner label={tr('Gemini is turning this into steps')} />}
            </div>
          </form>
          {rejected && (
            <div className="error" style={{ marginTop: '0.75rem' }}>
              <strong>{tr(rejected.message)}</strong>
              {rejected.unsupported.length > 0 && (
                <ul style={{ margin: '0.25rem 0 0' }}>
                  {rejected.unsupported.map((u) => (
                    <li key={u}>{u}</li>
                  ))}
                </ul>
              )}
              <div className="small">{tr('LineSight can only read results, send reports and alerts, open tickets, and (with approval) email or hold a batch.')}</div>
            </div>
          )}
        </Card>
      )}

      <ErrorNote error={error} />

      <div className="grid grid-2">
        {selected && spec && (
          <Card
            title={tr(spec.name)}
            aside={
              <div className="row">
                <SourceBadge source={source} />
                <StatusPill status={selected.status} />
              </div>
            }
          >
            <p className="muted" style={{ marginTop: 0 }}>
              {tr(spec.description)}
            </p>
            <ol className="steps">
              {workflowSteps(selected, lang).map((s, i) => (
                <li key={i}>
                  {s.label && <span className="step-kind">{s.label}</span>}
                  <span>{s.text}</span>
                </li>
              ))}
            </ol>
            <p className="small muted">{tr('You asked: “{request}”. Actions: {x}.', { request: selected.request, x: spec.actions.map((a) => tr(TOOL_LABELS[a.tool] ?? a.tool)).join(', ') })}</p>
            {selected.warnings.length > 0 && <p className="notice">{selected.warnings.join(' ')}</p>}
            {canEdit && (
              <div className="row" style={{ marginTop: '0.75rem' }}>
                <button className="btn" onClick={() => void test()} disabled={busy !== null}>
                  {busy === 'test' ? tr('Testing…') : tr("Test on yesterday's data")}
                </button>
                <button className="btn" onClick={() => void runReplay()} disabled={busy !== null} title={tr('Dry run on each of the last 30 days')}>
                  {busy === 'replay' ? tr('Replaying…') : tr('Replay last 30 days')}
                </button>
                <button className={`btn ${selected.status === 'active' ? 'btn-danger' : 'btn-success'}`} onClick={() => void toggle()} disabled={busy !== null}>
                  {selected.status === 'active' ? tr('Pause') : tr('Turn on')}
                </button>
                <button className="btn" onClick={() => void runNow()} disabled={busy !== null}>
                  {busy === 'run' ? tr('Running…') : tr('Run now')}
                </button>
              </div>
            )}
          </Card>
        )}

        {dryRun && (
          <Card
            title={tr("Test on yesterday's data")}
            aside={
              <span className="muted small">{tr('{date} · {events_checked} events checked', { date: dryRun.date, events_checked: dryRun.events_checked })}</span>
            }
          >
            <p className="explain" style={{ marginTop: 0 }}>{tr('{summary} Nothing was sent.', { summary: dryRun.summary })}</p>
            {dryRun.fired.length > 0 && (
              <ul className="steps" style={{ marginTop: '0.75rem' }}>
                {dryRun.fired.map((f, i) => (
                  <li key={i}>
                    <span className="step-kind">
                      {new Date(f.at).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })} · {f.line_id ?? tr('all lines')}
                    </span>
                    <span>{f.reason}</span>
                    {f.actions?.map((a, j) => (
                      <span key={j} className="small muted">
                        → {tr(TOOL_LABELS[a.tool] ?? a.tool)}
                        {a.to ? ` ${tr('to {to}', { to: a.to })}` : ''}
                        {a.needs_approval ? ` ${tr('(waits for approval)')}` : ''}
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
          <Card title={tr('Run result')} aside={<RunStatus status={run.status} />}>
            <p style={{ marginTop: 0 }}>{run.summary ?? tr('Fired {fired_count} time(s).', { fired_count: run.fired_count })}</p>
            {run.stopped_reason && <p className="notice">{run.stopped_reason}</p>}
            {(run.tool_calls ?? []).length > 0 && (
              <ul className="steps">
                {run.tool_calls!.map((t, i) => (
                  <li key={i}>
                    <span className="step-kind">
                      {tr(TOOL_LABELS[t.tool] ?? t.tool)} · {tr(t.status.replace(/_/g, ' '))}
                    </span>
                    {typeof (t.args.summary ?? t.args.message) === 'string' && <span className="small">{String(t.args.summary ?? t.args.message)}</span>}
                  </li>
                ))}
              </ul>
            )}
            {(run.approval_ids ?? []).length > 0 && (
              <p className="small">{tr('{n} action(s) wait for approval.', { n: run.approval_ids!.length })}{' '}<Link to="/approvals">{tr('Open approvals →')}</Link>
              </p>
            )}
          </Card>
        )}
      </div>

      {selected && runs.length > 0 && (
        <Card title={tr('Recent runs')}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{tr('When')}</th>
                  <th>{tr('Mode')}</th>
                  <th>{tr('Day checked')}</th>
                  <th className="num">{tr('Fired')}</th>
                  <th>{tr('Status')}</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r, i) => (
                  <tr key={r.id ?? i}>
                    <td className="small">{new Date(r.created_at).toLocaleString(dateLocale())}</td>
                    <td>{r.mode === 'dry_run' ? tr('Test') : tr('Live')}</td>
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

      <Card title={tr('All workflows')} aside={<SourceBadge source={listSource} />}>
        {workflows.length === 0 ? (
          <p className="empty">{tr('No workflows yet.')}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{tr('Name')}</th>
                  <th>{tr('What it does')}</th>
                  <th>{tr('Status')}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {workflows.map((w) => (
                  <tr key={w.id}>
                    <td>
                      <strong>{tr(w.workflow.name)}</strong>
                    </td>
                    <td className="small">{tr(w.workflow.description)}</td>
                    <td>
                      <StatusPill status={w.status} />
                    </td>
                    <td>
                      <button className="btn btn-sm" onClick={() => select(w)}>{tr('Open')}</button>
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
  const tr = useTr()
  const busyDays = replay.by_day.filter((d) => d.fired > 0)
  const days = replay.by_day.filter((d) => new Date(`${d.date}T00:00:00`).getDay() !== 0) // Sundays closed
  return (
    <ChartCard
      title={tr('Replay: last {days} days', { days: replay.days })}
      aside={
        <span className="muted small">
          {dayLabel(replay.from)} – {dayLabel(replay.to)}
        </span>
      }
      table={{ head: [tr('Day'), tr('Times fired')], rows: replay.by_day.map((d) => [dayLabel(d.date, true), d.had_data ? d.fired : tr('no data')]) }}
    >
      <div className="stats" style={{ marginBottom: '0.5rem' }}>
        <Stat label={tr('Would have fired')} value={replay.fired_total} unit={tr('times')} />
        <Stat label={tr('Days it fired')} value={replay.days_fired} unit={tr('of {days_with_data}', { days_with_data: replay.days_with_data })} hint={tr('days with data')} />
        <Stat label={tr('Average per working day')} value={replay.days_with_data ? (replay.fired_total / replay.days_with_data).toFixed(1) : '—'} />
      </div>
      <ColumnChart
        labels={days.map((d) => dayLabel(d.date))}
        fullLabels={days.map((d) => dayLabel(d.date, true))}
        series={[{ id: 'fired', name: tr('Times fired'), color: 'var(--series-1)', values: days.map((d) => (d.had_data ? d.fired : null)) }]}
        height={150}
        yMax={2}
        integer
      />
      <p className="small muted" style={{ margin: '0.25rem 0 0.75rem' }}>{tr('{summary} Nothing was sent.', { summary: replay.summary })}</p>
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
                {d.items.length > 1 && <span className="small muted">{tr('and {x} more', { x: d.items.length - 1 })}</span>}
              </li>
            ))}
        </ul>
      )}
    </ChartCard>
  )
}

function StatusPill({ status }: { status: Workflow['status'] }) {
  const tr = useTr()
  if (status === 'active') return <Pill tone="pass">{tr('On')}</Pill>
  if (status === 'paused') return <Pill>{tr('Paused')}</Pill>
  return <Pill tone="info">{tr('Draft')}</Pill>
}

const RUN_TONES: Record<string, 'pass' | 'check' | 'fail' | 'neutral'> = {
  done: 'pass',
  nothing_fired: 'neutral',
  waiting_approval: 'check',
  stopped_limit: 'fail',
  blocked_limit: 'fail',
}

function RunStatus({ status }: { status: string }) {
  const tr = useTr()
  return <Pill tone={RUN_TONES[status] ?? 'neutral'}>{tr(status.replace(/_/g, ' '))}</Pill>
}

function ReportTable({ report }: { report: DryRun['report'] }) {
  const tr = useTr()
  const lines = Object.entries(report ?? {})
  if (lines.length === 0) return null
  return (
    <div className="table-wrap" style={{ marginTop: '0.75rem' }}>
      <table>
        <thead>
          <tr>
            <th>{tr('Line')}</th>
            <th className="num">{tr('Inspected')}</th>
            <th className="num">{tr('Defect rate')}</th>
            <th className="num">{tr('Batch pass rate')}</th>
            <th>{tr('Top defect')}</th>
          </tr>
        </thead>
        <tbody>
          {lines.map(([line, r]) => (
            <tr key={line}>
              <td>{line}</td>
              <td className="num">{r.inspections ?? '—'}</td>
              <td className="num">{r.defect_rate !== undefined ? `${r.defect_rate}%` : '—'}</td>
              <td className="num">{r.batch_pass_rate != null ? `${r.batch_pass_rate}%` : '—'}</td>
              <td className="small">{r.top_defect ? defectName(r.top_defect) : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

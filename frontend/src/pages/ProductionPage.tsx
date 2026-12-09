import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { errorMessage } from '../api/client'
import { useAuth } from '../auth/useAuth'
import type { Role } from '../auth/roles'
import { Card, ErrorNote, PageHeader, Pill, Spinner, type Tone } from '../components/ui'
import { factoryDay } from '../modules/dashboard'
import {
  HOURS,
  RISK_TEXT,
  hourLabel,
  isBehind,
  listForecasts,
  listLines,
  listOutput,
  listStudyTasks,
  listStyles,
  nextHour,
  recordOutput,
  startStyle,
  type Forecast,
  type Line,
  type LineOutput,
  type StudyTask,
  type StyleRow,
} from '../modules/production'

const has = (role: Role | null | undefined, ...roles: Role[]) => Boolean(role && (role === 'admin' || roles.includes(role)))
const RISK_TONE: Record<Forecast['risk'], Tone> = { late: 'fail', tight: 'check', on_track: 'pass' }

/** Hourly output, shipment risk, line styles and time study tasks: the data the manager's workflows watch. */
export function ProductionPage() {
  const { user } = useAuth()
  const role = user?.role ?? null
  return (
    <>
      <PageHeader title="Production" subtitle="Hourly output, order risk and new styles. Workflows react to what is recorded here." />
      <div className="grid">
        {has(role, 'manager', 'supervisor') && <OutputCard />}
        <OrdersCard />
        {has(role, 'manager', 'engineer') && <StylesCard />}
      </div>
    </>
  )
}

function OutputCard() {
  const date = factoryDay()
  const [rows, setRows] = useState<LineOutput[] | null>(null)
  const [line, setLine] = useState('')
  const [hourChoice, setHour] = useState<number | null>(null)
  const [pieces, setPieces] = useState('')
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    listOutput(date)
      .then((r) => {
        setRows(r)
        setLine((l) => l || r[0]?.line_id || '')
      })
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [date])
  useEffect(load, [load])

  const current = rows?.find((r) => r.line_id === line)
  // Default: the first hour this line has no count for yet.
  const hour = hourChoice ?? (current ? nextHour(current.hours) : HOURS[0])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await recordOutput(line, hour, Number(pieces))
      const v = r.vs_target
      setNote(
        v.pct_of_target === null
          ? `Saved ${pieces} pieces for ${hourLabel(hour)}.`
          : `Saved. ${line} made ${v.per_hour} pieces in ${hourLabel(hour)}: ${v.pct_of_target}% of its ${v.target_per_hour}/hr target.`,
      )
      setPieces('')
      setHour(null)
      load()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title="Hourly output" aside={<span className="muted small">today · {date}</span>}>
      <p className="explain" style={{ marginTop: 0 }}>
        Record the pieces each line finished in each hour. A workflow can re-plan a line that stays behind.
      </p>
      <ErrorNote error={error} />
      <form className="row" onSubmit={(e) => void submit(e)}>
        <label>
          Line{' '}
          <select
            value={line}
            onChange={(e) => {
              setLine(e.target.value)
              setHour(null)
            }}
          >
            {rows?.map((r) => (
              <option key={r.line_id}>{r.line_id}</option>
            ))}
          </select>
        </label>
        <label>
          Hour{' '}
          <select value={hour} onChange={(e) => setHour(Number(e.target.value))}>
            {HOURS.map((h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Pieces <input type="number" min={0} max={5000} required value={pieces} onChange={(e) => setPieces(e.target.value)} style={{ width: '6rem' }} />
        </label>
        <button className="btn btn-primary" disabled={busy || !line || pieces === ''}>
          {busy ? 'Saving…' : 'Save'}
        </button>
      </form>
      {note && <p className="small">{note}</p>}
      {!rows ? (
        <Spinner label="Loading…" />
      ) : (
        <table style={{ marginTop: '0.75rem' }}>
          <thead>
            <tr>
              <th>Line</th>
              {HOURS.map((h) => (
                <th key={h}>{hourLabel(h)}</th>
              ))}
              <th>Total</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const by = Object.fromEntries(r.hours.map((h) => [h.hour, h.pieces]))
              const target = r.last_hour.target_per_hour
              return (
                <tr key={r.line_id}>
                  <th>{r.line_id}</th>
                  {HOURS.map((h) => (
                    <td key={h} className={by[h] !== undefined && isBehind(by[h], target) ? 'text-fail' : undefined}>
                      {by[h] ?? '—'}
                    </td>
                  ))}
                  <td>
                    <strong>{r.total}</strong>
                    {target ? <span className="muted small"> · target {target}/hr</span> : null}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </Card>
  )
}

function OrdersCard() {
  const [orders, setOrders] = useState<Forecast[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    listForecasts()
      .then(setOrders)
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [])
  return (
    <Card title="Orders: will they ship on time?">
      <p className="explain" style={{ marginTop: 0 }}>
        Each order's finish date from the pieces made a day and the final-check pass rate. A falling pass rate is used as it is now, not as last month.
      </p>
      <ErrorNote error={error} />
      {!orders ? (
        !error && <Spinner label="Loading…" />
      ) : orders.length === 0 ? (
        <p className="muted">No open orders.</p>
      ) : (
        <ul className="steps">
          {orders.map((o) => (
            <li key={o.order_id}>
              <span className="step-kind">
                <Pill tone={RISK_TONE[o.risk]}>{RISK_TEXT[o.risk]}</Pill> {o.order_id}
              </span>
              <span>
                <strong>{o.buyer ?? o.style_id}</strong> · {o.good_done.toLocaleString()} of {o.quantity.toLocaleString()} good pieces · due {o.due_date}
                {o.projected_finish ? ` · finishes ${o.projected_finish}` : ''}
              </span>
              <span className="small muted">{o.why}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function StylesCard() {
  const [lines, setLines] = useState<Line[]>([])
  const [styles, setStyles] = useState<StyleRow[]>([])
  const [tasks, setTasks] = useState<StudyTask[]>([])
  const [pick, setPick] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    Promise.all([listLines(), listStyles(), listStudyTasks()])
      .then(([l, s, t]) => {
        setLines(l)
        setStyles(s)
        setTasks(t)
      })
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [])
  useEffect(load, [load])

  async function change(line: Line) {
    const style = pick[line.id]
    if (!style) return
    setBusy(line.id)
    setError(null)
    try {
      await startStyle(line.id, style)
      // The style.started workflows run in the background; give them a moment, then refresh.
      setTimeout(load, 1500)
      load()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  return (
    <Card title="Line styles and time study tasks">
      <p className="explain" style={{ marginTop: 0 }}>
        Starting a new style on a line runs the "style started" workflows, e.g. scheduling a time study of each step.
      </p>
      <ErrorNote error={error} />
      <table>
        <tbody>
          {lines.map((l) => (
            <tr key={l.id}>
              <th>{l.name}</th>
              <td>{l.current_style_id ?? '—'}</td>
              <td>
                <select value={pick[l.id] ?? ''} onChange={(e) => setPick((p) => ({ ...p, [l.id]: e.target.value }))}>
                  <option value="">Start a style…</option>
                  {styles
                    .filter((s) => s.id !== l.current_style_id)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.id} · {s.name}
                      </option>
                    ))}
                </select>{' '}
                <button className="btn btn-sm" disabled={!pick[l.id] || busy !== null} onClick={() => void change(l)}>
                  {busy === l.id ? 'Starting…' : 'Start'}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4 style={{ marginBottom: '0.25rem' }}>Open time study tasks ({tasks.length})</h4>
      {tasks.length === 0 ? (
        <p className="muted small">None.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Due</th>
              <th>Line</th>
              <th>Style</th>
              <th>Step</th>
            </tr>
          </thead>
          <tbody>
            {tasks.map((t) => (
              <tr key={t.id}>
                <td>{t.due_date}</td>
                <td>{t.line_id}</td>
                <td>{t.style_id}</td>
                <td>{t.operation ?? t.operation_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}

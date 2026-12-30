import { dateLocale, useTr } from '../i18n'
import { useLineName } from '../components/useCatalog'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { errorMessage } from '../api/client'
import { useAuth } from '../auth/useAuth'
import type { Role } from '../auth/roles'
import { Card, ErrorNote, PageHeader, Pill, Spinner, Stat, type Tone } from '../components/ui'
import { ColumnChart } from '../components/charts'
import { dayLabel, formatNum } from '../components/chartMath'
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
  saveOrder,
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
  const tr = useTr()
  const { user } = useAuth()
  const role = user?.role ?? null
  return (
    <>
      <PageHeader title={tr('Production')} subtitle={tr('Hourly output, order risk and new styles. Workflows react to what is recorded here.')} />
      <div className="grid">
        {has(role, 'manager', 'supervisor') && <OutputCard />}
        <OrdersCard canEdit={['manager', 'merchandiser', 'admin'].includes(user?.role ?? '')} />
        {has(role, 'manager', 'engineer') && <StylesCard />}
      </div>
    </>
  )
}

function OutputCard() {
  const tr = useTr()
  const lineName = useLineName()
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
          ? tr('Saved {pieces} pieces for {x}.', { pieces, x: hourLabel(hour) })
          : tr('Saved. {line} made {per_hour} pieces in {x}: {pct_of_target}% of its {target_per_hour}/hr target.', { line, per_hour: v.per_hour, x: hourLabel(hour), pct_of_target: v.pct_of_target, target_per_hour: v.target_per_hour }),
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
    <Card
      title={tr('Hourly output')}
      aside={<span className="muted small">{tr('Today · {x}', { x: new Date(`${date}T00:00`).toLocaleDateString(dateLocale(), { weekday: 'short', day: 'numeric', month: 'short' }) })}</span>}
    >
      <p className="card-sub">{tr('Record the pieces each line finished in each hour. A workflow can re-plan a line that stays behind.')}</p>
      <ErrorNote error={error} />
      <form className="inline-form" onSubmit={(e) => void submit(e)}>
        <label>{tr('Line')}{' '}<select
            value={line}
            onChange={(e) => {
              setLine(e.target.value)
              setHour(null)
            }}
          >
            {rows?.map((r) => (
              <option key={r.line_id} value={r.line_id}>
                {lineName(r.line_id)}
              </option>
            ))}
          </select>
        </label>
        <label>{tr('Hour')}{' '}<select value={hour} onChange={(e) => setHour(Number(e.target.value))}>
            {HOURS.map((h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </label>
        <label>{tr('Pieces')}{' '}<input type="number" min={0} max={5000} required value={pieces} onChange={(e) => setPieces(e.target.value)} style={{ width: '6rem' }} />
        </label>
        <button className="btn btn-primary" disabled={busy || !line || pieces === ''}>
          {busy ? tr('Saving…') : tr('Save')}
        </button>
      </form>
      {note && <p className="small">{note}</p>}
      {!rows ? (
        <Spinner label={tr('Loading…')} />
      ) : (
        <>
          <div className="grid grid-2" style={{ marginTop: '1rem', marginBottom: 0 }}>
            {rows.map((r) => {
              const by = Object.fromEntries(r.hours.map((h) => [h.hour, h.pieces]))
              const target = r.last_hour.target_per_hour
              const behind = r.hours.filter((h) => isBehind(h.pieces, target)).length
              return (
                <div key={r.line_id}>
                  <div className="row" style={{ justifyContent: 'space-between', marginBottom: '0.25rem' }}>
                    <h3>
                      {lineName(r.line_id)}{' '}
                      <span className="muted small">{tr('· {x} pieces in {n} h', { x: formatNum(r.total), n: r.hours.length })}</span>
                    </h3>
                    {r.hours.length > 0 && (behind ? <Pill tone="check">{tr('{behind} h behind', { behind })}</Pill> : <Pill tone="pass">{tr('On target')}</Pill>)}
                  </div>
                  {r.hours.length === 0 ? (
                    <div className="chart-empty" style={{ height: 64 }}>{tr('No counts recorded yet today{x}', { x: target ? ` ${tr('· target {target}/hr', { target })}` : '' })}</div>
                  ) : (
                    <ColumnChart
                      labels={HOURS.map(hourLabel)}
                      series={[{ id: r.line_id, name: tr('Pieces'), color: 'var(--series-1)', values: HOURS.map((h) => by[h] ?? null) }]}
                      height={150}
                      refLine={target ? { value: target, label: tr('Target {target}/hr', { target }) } : undefined}
                      highlight={(_, __, v) => isBehind(v, target)}
                    />
                  )}
                </div>
              )
            })}
          </div>
          <details style={{ marginTop: '0.75rem' }}>
            <summary className="small muted" style={{ cursor: 'pointer' }}>{tr('Show as table')}</summary>
            <div className="table-wrap">
              <table style={{ marginTop: '0.5rem' }}>
                <thead>
                  <tr>
                    <th>{tr('Line')}</th>
                    {HOURS.map((h) => (
                      <th key={h} className="num">
                        {hourLabel(h)}
                      </th>
                    ))}
                    <th className="num">{tr('Total')}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const by = Object.fromEntries(r.hours.map((h) => [h.hour, h.pieces]))
                    const target = r.last_hour.target_per_hour
                    return (
                      <tr key={r.line_id}>
                        <th>{lineName(r.line_id)}</th>
                        {HOURS.map((h) => (
                          <td key={h} className={`num ${by[h] !== undefined && isBehind(by[h], target) ? 'text-fail' : ''}`}>
                            {by[h] ?? '—'}
                          </td>
                        ))}
                        <td className="num">
                          <strong>{r.total}</strong>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </Card>
  )
}

function OrdersCard({ canEdit }: { canEdit: boolean }) {
  const tr = useTr()
  const [orders, setOrders] = useState<Forecast[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const reload = useCallback(() => {
    listForecasts()
      .then(setOrders)
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [])
  useEffect(reload, [reload])
  return (
    <Card
      title={tr('Orders: will they ship on time?')}
      aside={
        canEdit && (
          <button type="button" className="btn btn-sm" onClick={() => setAdding((a) => !a)}>
            {adding ? tr('Close') : tr('Add order')}
          </button>
        )
      }
    >
      {adding && (
        <NewOrderForm
          onSaved={() => {
            setAdding(false)
            reload()
          }}
        />
      )}
      <p className="card-sub">{tr("Finish date from pieces made a day × the recent final-check pass rate. A falling pass rate is used as it is now, not last month's.")}</p>
      <ErrorNote error={error} />
      {!orders ? (
        !error && <Spinner label={tr('Loading…')} />
      ) : orders.length === 0 ? (
        <p className="muted">{tr('No open orders.')}</p>
      ) : (
        <>
          <div className="stats" style={{ marginBottom: '0.75rem' }}>
            <Stat label={tr('Open orders')} value={orders.length} hint={tr('{x} pieces ordered', { x: formatNum(orders.reduce((t, o) => t + o.quantity, 0)) })} />
            <Stat
              label={tr('At risk')}
              value={orders.filter((o) => o.risk !== 'on_track').length}
              tone={orders.some((o) => o.risk === 'late') ? 'fail' : orders.some((o) => o.risk === 'tight') ? 'check' : 'pass'}
              hint={tr('{n} late · {n2} tight', { n: orders.filter((o) => o.risk === 'late').length, n2: orders.filter((o) => o.risk === 'tight').length })}
            />
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{tr('Order')}</th>
                  <th>{tr('Risk')}</th>
                  <th style={{ minWidth: 180 }}>{tr('Good pieces done')}</th>
                  <th className="num">{tr('Per day')}</th>
                  <th className="num">{tr('Due')}</th>
                  <th className="num">{tr('Finishes')}</th>
                  <th className="num">{tr('Spare days')}</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => {
                  const done = Math.min(o.good_done / o.quantity, 1)
                  return (
                    <tr key={o.order_id} title={o.why}>
                      <th>
                        {o.order_id}
                        <div className="muted small" style={{ fontWeight: 400 }}>
                          {o.buyer ?? o.style_id}
                        </div>
                      </th>
                      <td>
                        <Pill tone={RISK_TONE[o.risk]}>{tr(RISK_TEXT[o.risk])}</Pill>
                      </td>
                      <td>
                        <div className="progress" role="img" aria-label={tr('{x}% done', { x: Math.round(done * 100) })}>
                          <span style={{ width: `${done * 100}%`, background: 'var(--series-1)' }} />
                        </div>
                        <div className="small muted tabular" style={{ marginTop: 3 }}>
                          {formatNum(o.good_done)} / {formatNum(o.quantity)} · {Math.round(done * 100)}%
                        </div>
                      </td>
                      <td className="num">
                        {o.pieces_per_day ? formatNum(Math.round(o.pieces_per_day)) : '—'}
                        <div className="muted small">{o.pass_rate_used !== null ? tr('{x}% pass', { x: Math.round(o.pass_rate_used * 100) }) : ''}</div>
                      </td>
                      <td className="num">{dayLabel(o.due_date)}</td>
                      <td className={`num ${o.risk === 'late' ? 'text-fail' : ''}`}>{o.projected_finish ? dayLabel(o.projected_finish) : '—'}</td>
                      <td className="num">{o.slack_days ?? '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {orders
            .filter((o) => o.risk !== 'on_track')
            .map((o) => (
              <p key={o.order_id} className="explain small">
                <strong>{o.order_id}:</strong> {o.why}
              </p>
            ))}
        </>
      )}
    </Card>
  )
}

function StylesCard() {
  const tr = useTr()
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
    <Card title={tr('Line styles and time study tasks')}>
      <p className="card-sub">{tr('Starting a new style on a line runs the "style started" workflows, e.g. scheduling a time study of each step.')}</p>
      <ErrorNote error={error} />
      <table>
        <tbody>
          {lines.map((l) => (
            <tr key={l.id}>
              <th>{l.name}</th>
              <td>{l.current_style_id ?? '—'}</td>
              <td>
                <select style={{ width: 'auto', minWidth: 220 }} value={pick[l.id] ?? ''} onChange={(e) => setPick((p) => ({ ...p, [l.id]: e.target.value }))}>
                  <option value="">{tr('Start a style…')}</option>
                  {styles
                    .filter((s) => s.id !== l.current_style_id)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.id} · {s.name}
                      </option>
                    ))}
                </select>{' '}
                <button className="btn btn-sm" disabled={!pick[l.id] || busy !== null} onClick={() => void change(l)}>
                  {busy === l.id ? tr('Starting…') : tr('Start')}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4 style={{ marginBottom: '0.25rem' }}>{tr('Open time study tasks ({n})', { n: tasks.length })}</h4>
      {tasks.length === 0 ? (
        <p className="muted small">{tr('None.')}</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>{tr('Due')}</th>
              <th>{tr('Line')}</th>
              <th>{tr('Style')}</th>
              <th>{tr('Step')}</th>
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

function NewOrderForm({ onSaved }: { onSaved: () => void }) {
  const tr = useTr()
  const [styles, setStyles] = useState<StyleRow[]>([])
  const [lines, setLines] = useState<Line[]>([])
  const [form, setForm] = useState({ id: '', style_id: '', buyer: '', quantity: '', due_date: '', line_ids: [] as string[], good_pieces_before: '0' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    listStyles()
      .then(setStyles)
      .catch(() => setStyles([]))
    listLines()
      .then(setLines)
      .catch(() => setLines([]))
  }, [])
  const set = (k: keyof typeof form, v: string | string[]) => setForm((f) => ({ ...f, [k]: v }))
  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await saveOrder({
        id: form.id.trim(),
        style_id: form.style_id,
        buyer: form.buyer.trim(),
        quantity: Number(form.quantity),
        due_date: form.due_date,
        line_ids: form.line_ids,
        good_pieces_before: Number(form.good_pieces_before) || 0,
      })
      onSaved()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form className="form" onSubmit={submit} style={{ marginBottom: '1rem' }}>
      <div className="form-row">
        <label>
          <span className="field-label">{tr('Order number')}</span>
          <input value={form.id} onChange={(e) => set('id', e.target.value)} placeholder="ORD-7900" pattern="[A-Za-z0-9_-]+" required />
        </label>
        <label>
          <span className="field-label">{tr('Style')}</span>
          <select value={form.style_id} onChange={(e) => set('style_id', e.target.value)} required>
            <option value="">{tr('Choose…')}</option>
            {styles.map((st) => (
              <option key={st.id} value={st.id}>
                {st.id} · {st.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="field-label">{tr('Buyer')}</span>
          <input value={form.buyer} onChange={(e) => set('buyer', e.target.value)} />
        </label>
      </div>
      <div className="form-row">
        <label>
          <span className="field-label">{tr('Pieces ordered')}</span>
          <input type="number" min={1} value={form.quantity} onChange={(e) => set('quantity', e.target.value)} required />
        </label>
        <label>
          <span className="field-label">{tr('Ship by')}</span>
          <input type="date" value={form.due_date} onChange={(e) => set('due_date', e.target.value)} required />
        </label>
        <label>
          <span className="field-label">{tr('Good pieces already made')}</span>
          <input type="number" min={0} value={form.good_pieces_before} onChange={(e) => set('good_pieces_before', e.target.value)} />
        </label>
      </div>
      <div className="row">
        <span className="field-label">{tr('Lines making it')}</span>
        {lines.map((l) => (
          <label key={l.id} className="row small">
            <input
              type="checkbox"
              checked={form.line_ids.includes(l.id)}
              onChange={(e) => set('line_ids', e.target.checked ? [...form.line_ids, l.id] : form.line_ids.filter((x) => x !== l.id))}
            />
            {l.name}
          </label>
        ))}
        <button className="btn btn-primary" disabled={busy || form.line_ids.length === 0}>
          {busy ? tr('Saving…') : tr('Save order')}
        </button>
      </div>
      <ErrorNote error={error} />
    </form>
  )
}

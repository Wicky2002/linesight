import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import { errorMessage } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { canOpen } from '../nav'
import { ErrorNote, PageHeader, Pill, Stat } from '../components/ui'
import { ChartCard, ColumnChart, LineChart, RankBars, Segmented, type Series } from '../components/charts'
import { colorFor, dayLabel, delta, formatNum, formatPct } from '../components/chartMath'
import {
  factoryDay,
  loadDashboard,
  loadTrends,
  workingDays,
  type DashboardSources,
  type DashboardSummary,
  type DayTotals,
  type LineSummary,
  type Trends,
} from '../modules/dashboard'
import { HOURS, findCauses, hourLabel, listOutput, type CauseReport, type LineOutput } from '../modules/production'

const REFRESH_MS = 30_000
/** Same threshold as the example workflow ("defects above 3%"). */
const DEFECT_LIMIT = 3
/** A batch passes final check at 90% of its pieces in spec (seed style threshold). */
const BATCH_PASS = 90
const RANGES = [
  { value: 7, label: '7 days' },
  { value: 14, label: '14 days' },
  { value: 30, label: '30 days' },
]

const label = (s: string | null | undefined) => (s ? s.replace(/_/g, ' ') : '—')

export function DashboardPage() {
  const { user } = useAuth()
  const [days, setDays] = useState(14)
  const [line, setLine] = useState<string>('all')
  const [offset, setOffset] = useState(0)
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [sources, setSources] = useState<DashboardSources | null>(null)
  const [trends, setTrends] = useState<Trends | null>(null)
  const [hourly, setHourly] = useState<LineOutput[]>([])
  const [loadedKey, setLoadedKey] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const today = factoryDay()
  const date = factoryDay(offset)

  const key = `${date}|${days}`
  const loading = refreshing || loadedKey !== key

  const load = useCallback(() => {
    return Promise.all([loadDashboard(date), loadTrends(days, today).catch(() => null), listOutput(date).catch(() => [] as LineOutput[])])
      .then(([s, t, h]) => {
        setSummary(s.data)
        setSources(s.sources)
        setTrends(t)
        setHourly(h)
        setError(null)
      })
      .catch((e: unknown) => setError(errorMessage(e)))
      .finally(() => setLoadedKey(`${date}|${days}`))
  }, [date, days, today])

  function refresh() {
    setRefreshing(true)
    void load().finally(() => setRefreshing(false))
  }

  useEffect(() => {
    void load()
    const t = setInterval(() => void load(), REFRESH_MS)
    return () => clearInterval(t)
  }, [load])

  const allLines = trends?.lines ?? summary?.lines.map((l) => l.line_id) ?? []
  const shown = line === 'all' ? allLines : [line]
  const lineName = (id: string) => summary?.lines.find((l) => l.line_id === id)?.name ?? id

  return (
    <>
      <PageHeader
        title="Operations overview"
        subtitle={trends ? `${dayLabel(trends.from, true)} – ${dayLabel(trends.to, true)} · working days · refreshes every 30 s` : 'Loading…'}
        actions={
          <button className="btn btn-sm" onClick={refresh} disabled={loading}>
            {loading ? 'Refreshing…' : 'Refresh'}
          </button>
        }
      />
      <div className="filters">
        <Segmented label="Period" options={RANGES} value={days} onChange={setDays} />
        <Segmented
          label="Line"
          options={[{ value: 'all', label: 'All lines' }, ...allLines.map((id) => ({ value: id, label: lineName(id) }))]}
          value={line}
          onChange={setLine}
        />
      </div>
      <ErrorNote error={error} />

      <div className={loading && trends ? 'loading-frame' : undefined}>
        {trends && <Kpis trends={trends} lines={shown} pending={summary?.pending_approvals ?? null} canApprove={canOpen(user?.role ?? null, '/approvals')} />}
        {trends?.sample_output && (
          <p className="small muted">
            Sample data. Daily output against target follows real 2015 records from a garment factory in Bangladesh (
            <a href="https://doi.org/10.24432/C51S6D" target="_blank" rel="noreferrer">
              UCI dataset, CC BY 4.0
            </a>
            ). Quality checks are made up.
          </p>
        )}
        {trends && <TrendCharts trends={trends} lines={shown} allLines={allLines} lineName={lineName} />}
        {!trends && sources && !sources.production && (
          <p className="notice" style={{ marginBottom: '1rem' }}>
            Trends need the API (<code>GET /dashboard/trends</code>). Showing sample numbers for the day only.
          </p>
        )}

        <div className="row" style={{ justifyContent: 'space-between', margin: '1.5rem 0 0.75rem' }}>
          <h2>Line status · {dayLabel(date, true)}</h2>
          <Segmented
            label="Day"
            options={[
              { value: 0, label: 'Today' },
              { value: -1, label: 'Yesterday' },
            ]}
            value={offset}
            onChange={setOffset}
          />
        </div>
        {summary && offset === 0 && summary.lines.every((l) => l.inspections === 0) && (
          <p className="notice" style={{ marginBottom: '1rem' }}>
            No quality checks yet today.{' '}
            <button className="link-btn" onClick={() => setOffset(-1)}>
              Show yesterday
            </button>
          </p>
        )}
        <div className="grid grid-2">
          {summary?.lines
            .filter((l) => shown.includes(l.line_id))
            .map((l) => (
              <LineStatus
                key={l.line_id}
                line={l}
                date={date}
                hourly={hourly.find((h) => h.line_id === l.line_id)}
                canAsk={['manager', 'admin', 'supervisor', 'engineer'].includes(user?.role ?? '') && Boolean(sources?.production)}
              />
            ))}
        </div>
      </div>
    </>
  )
}

/** One period's totals summed across the chosen lines. */
function combine(rows: DayTotals[]): DayTotals {
  const sum = (k: 'pieces' | 'inspections' | 'failed' | 'batches') => rows.reduce((s, r) => s + r[k], 0)
  const pieces = sum('pieces')
  const hours = rows.reduce((s, r) => s + (r.per_hour ? r.pieces / r.per_hour : 0), 0)
  const inspections = sum('inspections')
  const failed = sum('failed')
  const batched = rows.filter((r) => r.batch_pass_rate !== null)
  const weight = batched.reduce((s, r) => s + r.batches, 0)
  return {
    pieces,
    per_hour: hours ? Math.round((pieces / hours) * 10) / 10 : null,
    inspections,
    failed,
    defect_rate: inspections ? Math.round((failed / inspections) * 1000) / 10 : null,
    batches: sum('batches'),
    batch_pass_rate: weight ? Math.round((batched.reduce((s, r) => s + (r.batch_pass_rate ?? 0) * r.batches, 0) / weight) * 10) / 10 : null,
  }
}

function Kpis({ trends, lines, pending, canApprove }: { trends: Trends; lines: string[]; pending: number | null; canApprove: boolean }) {
  const cur = combine(lines.map((l) => trends.totals.by_line[l]))
  const prev = combine(lines.map((l) => trends.totals.previous_by_line[l]))
  const daily = workingDays(trends).map((d) => combine(lines.map((l) => d.lines[l])))
  const target = lines.reduce((s, l) => s + (trends.target_per_hour[l] ?? 0), 0) / Math.max(lines.length, 1)
  const vs = `previous ${trends.days} days`
  return (
    <div className="stats">
      <Stat
        label="Pieces produced"
        value={formatNum(cur.pieces)}
        delta={{ pct: delta(cur.pieces, prev.pieces), goodWhenUp: true, vs }}
        trend={daily.map((d) => (d.pieces ? d.pieces : null))}
      />
      <Stat
        label="Pieces per line-hour"
        value={cur.per_hour ?? '—'}
        unit={target ? `/ ${formatNum(target)} target` : undefined}
        delta={{ pct: delta(cur.per_hour, prev.per_hour), goodWhenUp: true, vs }}
        trend={daily.map((d) => d.per_hour)}
      />
      <Stat
        label="Inline defect rate"
        value={cur.defect_rate === null ? '—' : formatPct(cur.defect_rate)}
        tone={cur.defect_rate !== null && cur.defect_rate > DEFECT_LIMIT ? 'fail' : undefined}
        delta={{ pct: delta(cur.defect_rate, prev.defect_rate), goodWhenUp: false, vs }}
        trend={daily.map((d) => d.defect_rate)}
      />
      <Stat
        label="Final-check pass rate"
        value={cur.batch_pass_rate === null ? '—' : formatPct(cur.batch_pass_rate)}
        delta={{ pct: delta(cur.batch_pass_rate, prev.batch_pass_rate), goodWhenUp: true, vs }}
        trend={daily.map((d) => d.batch_pass_rate)}
      />
      <Stat
        label="Waiting for approval"
        value={pending ?? '—'}
        tone={pending ? 'check' : undefined}
        hint={canApprove ? <Link to="/approvals">Review approvals →</Link> : 'a manager decides'}
      />
    </div>
  )
}

function TrendCharts({ trends, lines, allLines, lineName }: { trends: Trends; lines: string[]; allLines: string[]; lineName: (id: string) => string }) {
  const days = useMemo(() => workingDays(trends), [trends])
  const labels = days.map((d) => dayLabel(d.date))
  const full = days.map((d) => dayLabel(d.date, true))
  const mk = (pick: (t: DayTotals) => number | null): Series[] =>
    lines.map((l) => ({ id: l, name: lineName(l), color: colorFor(l, allLines), values: days.map((d) => pick(d.lines[l])) }))
  const target = trends.target_per_hour[lines[0]] ?? undefined

  const perHour = mk((t) => t.per_hour)
  const defectRate = mk((t) => (t.inspections ? t.defect_rate : null))
  // Pass rates sit at 90-100%, so chart the out-of-spec share instead: small numbers, bad days stand out.
  const outOfSpec = mk((t) => (t.batches && t.batch_pass_rate !== null ? Math.round((100 - t.batch_pass_rate) * 10) / 10 : null))
  const table = (series: Series[], unit = '') => ({
    head: ['Day', ...series.map((s) => s.name)],
    rows: days.map((_, i) => [full[i], ...series.map((s) => (s.values[i] === null ? '—' : `${formatNum(s.values[i] as number)}${unit}`))]),
  })
  const totalDefects = trends.defects_by_type.reduce((s, d) => s + d.count, 0)

  return (
    <>
      <div className="grid grid-wide">
        <ChartCard title="Output per line-hour" subtitle="Daily average of the hours supervisors counted, against the plan's target" table={table(perHour)}>
          <LineChart labels={labels} fullLabels={full} series={perHour} unit=" / hr" refLine={target ? { value: target, label: `Target ${target}/hr` } : undefined} />
        </ChartCard>
        <ChartCard
          title="Defects by type"
          subtitle={`${totalDefects} defects on failed pieces, all lines`}
          table={{ head: ['Defect', 'Count'], rows: trends.defects_by_type.map((d) => [label(d.type), d.count]) }}
        >
          <RankBars rows={trends.defects_by_type.slice(0, 6).map((d) => ({ label: label(d.type), value: d.count }))} />
        </ChartCard>
      </div>
      <div className="grid grid-wide">
        <ChartCard title="Inline defect rate" subtitle={`Failed pieces as a share of pieces checked · limit ${DEFECT_LIMIT}%`} table={table(defectRate, '%')}>
          <LineChart labels={labels} fullLabels={full} series={defectRate} unit="%" refLine={{ value: DEFECT_LIMIT, label: `Limit ${DEFECT_LIMIT}%` }} />
        </ChartCard>
        <ChartCard
          title="Failed pieces by step"
          subtitle="The operation each failure was traced to, all lines"
          table={{ head: ['Step', 'Failed pieces'], rows: trends.failures_by_operation.map((f) => [f.name, f.count]) }}
        >
          <RankBars rows={trends.failures_by_operation.slice(0, 6).map((f) => ({ label: f.name, value: f.count }))} />
        </ChartCard>
      </div>
      <ChartCard
        title="Pieces out of spec at final check"
        subtitle={`Share of measured pieces outside tolerance, per day · over ${100 - BATCH_PASS}% fails the batch (red)`}
        table={table(outOfSpec, '%')}
      >
        <ColumnChart
          labels={labels}
          fullLabels={full}
          series={outOfSpec}
          unit="%"
          height={180}
          yMax={20}
          refLine={{ value: 100 - BATCH_PASS, label: `Batch fails above ${100 - BATCH_PASS}%` }}
          highlight={(_, __, v) => v > 100 - BATCH_PASS}
        />
      </ChartCard>
    </>
  )
}

function LineStatus({ line: l, date, hourly, canAsk }: { line: LineSummary; date: string; hourly?: LineOutput; canAsk: boolean }) {
  const target = l.target_per_hour ?? hourly?.last_hour.target_per_hour ?? null
  const counts = Object.fromEntries((hourly?.hours ?? []).map((h) => [h.hour, h.pieces]))
  const series: Series[] = [{ id: l.line_id, name: 'Pieces', color: 'var(--series-1)', values: HOURS.map((h) => counts[h] ?? null) }]
  const behind = (hourly?.hours ?? []).filter((h) => target && h.pieces < target * 0.8).length
  const over = l.defect_rate !== null && l.defect_rate > DEFECT_LIMIT
  return (
    <section className="card">
      <div className="card-head">
        <h2>
          {l.name} <span className="muted small">· {l.style_id ?? 'no style'}</span>
        </h2>
        {over ? (
          <Pill tone="fail">Defects above {DEFECT_LIMIT}%</Pill>
        ) : behind ? (
          <Pill tone="check">
            {behind} h under 80% of target
          </Pill>
        ) : (
          <Pill tone="pass">On track</Pill>
        )}
      </div>
      {hourly && hourly.hours.length > 0 ? (
        <>
          <p className="card-sub">
            {formatNum(hourly.total)} pieces in {hourly.hours.length} h · hours under 80% of target are red
          </p>
          <ColumnChart
            labels={HOURS.map(hourLabel)}
            series={series}
            height={150}
            refLine={target ? { value: target, label: `Target ${target}/hr` } : undefined}
            highlight={(_, __, v) => Boolean(target) && v < (target as number) * 0.8}
          />
        </>
      ) : (
        <p className="card-sub">No hourly counts yet · planned rate {l.planned_pieces_per_hour ?? l.pieces_per_hour ?? '—'} / hr</p>
      )}
      <table className="kv" style={{ marginTop: '0.5rem' }}>
        <tbody>
          <tr>
            <th>Bottleneck</th>
            <td>
              {l.bottleneck_operation ?? '—'}
              {l.efficiency !== null && <span className="muted small"> · line {formatPct(Math.round(l.efficiency * 100))} balanced</span>}
            </td>
          </tr>
          <tr>
            <th>Inline checks</th>
            <td>
              <span className={over ? 'text-fail' : undefined}>{l.defect_rate === null ? '—' : formatPct(l.defect_rate)}</span>
              <span className="muted small">
                {' '}
                · {l.failed} failed of {l.inspections}
                {l.top_defect ? ` · mostly ${label(l.top_defect)}` : ''}
                {l.top_defect_operation ? ` at ${l.top_defect_operation}` : ''}
              </span>
            </td>
          </tr>
          <tr>
            <th>Final check</th>
            <td>
              {l.batch_pass_rate === null ? '—' : formatPct(l.batch_pass_rate)}
              <span className="muted small">
                {' '}
                · {l.batches} batch{l.batches === 1 ? '' : 'es'}
                {l.batches_failed.length > 0 && ` · failed ${l.batches_failed.join(', ')}`}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
      {canAsk && l.failed > 0 && <WhyPanel line={l} date={date} />}
    </section>
  )
}

/** The cause finder: quality → time study → line plan → maintenance, for the step with most failures. */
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
      <div className="why" style={{ marginTop: '0.75rem' }}>
        <button className="btn btn-sm" onClick={() => void ask()} disabled={busy}>
          {busy ? 'Looking…' : 'Find the cause of the defects'}
        </button>
        <ErrorNote error={error} />
      </div>
    )
  }
  const top = report.causes[0]
  return (
    <div className="why" style={{ marginTop: '0.75rem' }}>
      <div className="step-kind">Most likely cause</div>
      <p style={{ margin: '0.1rem 0 0.25rem', fontWeight: 600 }}>{top ? top.title : report.summary}</p>
      {top && (
        <p className="small" style={{ margin: 0 }}>
          Next: {top.suggestion}
        </p>
      )}
      <ul className="evidence">
        {report.evidence.map((e, i) => (
          <li key={i}>
            <b>{e.source.replace(/_/g, ' ')}</b>
            <span>{e.text}</span>
          </li>
        ))}
      </ul>
      {report.causes.length > 1 && (
        <div style={{ marginTop: '0.6rem' }}>
          <div className="step-kind" style={{ marginBottom: '0.3rem' }}>
            All causes, by score
          </div>
          <RankBars rows={report.causes.map((c) => ({ label: c.title, value: c.score }))} format={(v) => v.toFixed(1)} />
        </div>
      )}
    </div>
  )
}

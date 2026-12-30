import { useTr } from '../i18n'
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
import { defectName } from '../modules/quality'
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

const label = (s: string | null | undefined) => (s ? defectName(s) : '—')

export function DashboardPage() {
  const tr = useTr()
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
        title={tr('Operations overview')}
        subtitle={trends ? tr('{x} – {x2} · working days · refreshes every 30 s', { x: dayLabel(trends.from, true), x2: dayLabel(trends.to, true) }) : tr('Loading…')}
        actions={
          <button className="btn btn-sm" onClick={refresh} disabled={loading}>
            {loading ? tr('Refreshing…') : tr('Refresh')}
          </button>
        }
      />
      <div className="filters">
        <Segmented label={tr('Period')} options={RANGES.map((r) => ({ ...r, label: tr(r.label) }))} value={days} onChange={setDays} />
        <Segmented
          label={tr('Line')}
          options={[{ value: 'all', label: tr('All lines') }, ...allLines.map((id) => ({ value: id, label: lineName(id) }))]}
          value={line}
          onChange={setLine}
        />
      </div>
      <ErrorNote error={error} />

      <div className={loading && trends ? 'loading-frame' : undefined}>
        {trends && <Kpis trends={trends} lines={shown} pending={summary?.pending_approvals ?? null} canApprove={canOpen(user?.role ?? null, '/approvals')} />}
        {trends?.sample_output && (
          <p className="small muted">{tr('Sample data. Daily output against target follows real 2015 records from a garment factory in Bangladesh (')}<a href="https://doi.org/10.24432/C51S6D" target="_blank" rel="noreferrer">{tr('UCI dataset, CC BY 4.0')}</a>{tr('). Quality checks are made up.')}</p>
        )}
        {trends && <TrendCharts trends={trends} lines={shown} allLines={allLines} lineName={lineName} />}
        {!trends && sources && !sources.production && (
          <p className="notice" style={{ marginBottom: '1rem' }}>{tr('Trends need the API (')}<code>GET /dashboard/trends</code>{tr('). Showing sample numbers for the day only.')}</p>
        )}

        <div className="row" style={{ justifyContent: 'space-between', margin: '1.5rem 0 0.75rem' }}>
          <h2>{tr('Line status · {x}', { x: dayLabel(date, true) })}</h2>
          <Segmented
            label={tr('Day')}
            options={[
              { value: 0, label: tr('Today') },
              { value: -1, label: tr('Yesterday') },
            ]}
            value={offset}
            onChange={setOffset}
          />
        </div>
        {summary && offset === 0 && summary.lines.every((l) => l.inspections === 0) && (
          <p className="notice" style={{ marginBottom: '1rem' }}>{tr('No quality checks yet today.')}{' '}<button className="link-btn" onClick={() => setOffset(-1)}>{tr('Show yesterday')}</button>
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
  const tr = useTr()
  const cur = combine(lines.map((l) => trends.totals.by_line[l]))
  const prev = combine(lines.map((l) => trends.totals.previous_by_line[l]))
  const daily = workingDays(trends).map((d) => combine(lines.map((l) => d.lines[l])))
  const target = lines.reduce((s, l) => s + (trends.target_per_hour[l] ?? 0), 0) / Math.max(lines.length, 1)
  const vs = tr('previous {n} days', { n: trends.days })
  return (
    <div className="stats">
      <Stat
        label={tr('Pieces produced')}
        value={formatNum(cur.pieces)}
        delta={{ pct: delta(cur.pieces, prev.pieces), goodWhenUp: true, vs }}
        trend={daily.map((d) => (d.pieces ? d.pieces : null))}
      />
      <Stat
        label={tr('Pieces per line-hour')}
        value={cur.per_hour ?? '—'}
        unit={target ? tr('/ {x} target', { x: formatNum(target) }) : undefined}
        delta={{ pct: delta(cur.per_hour, prev.per_hour), goodWhenUp: true, vs }}
        trend={daily.map((d) => d.per_hour)}
      />
      <Stat
        label={tr('Inline defect rate')}
        value={cur.defect_rate === null ? '—' : formatPct(cur.defect_rate)}
        tone={cur.defect_rate !== null && cur.defect_rate > DEFECT_LIMIT ? 'fail' : undefined}
        delta={{ pct: delta(cur.defect_rate, prev.defect_rate), goodWhenUp: false, vs }}
        trend={daily.map((d) => d.defect_rate)}
      />
      <Stat
        label={tr('Final-check pass rate')}
        value={cur.batch_pass_rate === null ? '—' : formatPct(cur.batch_pass_rate)}
        delta={{ pct: delta(cur.batch_pass_rate, prev.batch_pass_rate), goodWhenUp: true, vs }}
        trend={daily.map((d) => d.batch_pass_rate)}
      />
      <Stat
        label={tr('Waiting for approval')}
        value={pending ?? '—'}
        tone={pending ? 'check' : undefined}
        hint={canApprove ? <Link to="/approvals">{tr('Review approvals →')}</Link> : tr('a manager decides')}
      />
    </div>
  )
}

function TrendCharts({ trends, lines, allLines, lineName }: { trends: Trends; lines: string[]; allLines: string[]; lineName: (id: string) => string }) {
  const tr = useTr()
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
    head: [tr('Day'), ...series.map((s) => s.name)],
    rows: days.map((_, i) => [full[i], ...series.map((s) => (s.values[i] === null ? '—' : `${formatNum(s.values[i] as number)}${unit}`))]),
  })
  const totalDefects = trends.defects_by_type.reduce((s, d) => s + d.count, 0)

  return (
    <>
      <div className="grid grid-wide">
        <ChartCard title={tr('Output per line-hour')} subtitle={tr("Daily average of the hours supervisors counted, against the plan's target")} table={table(perHour)}>
          <LineChart labels={labels} fullLabels={full} series={perHour} unit={` ${tr('/ hr')}`} refLine={target ? { value: target, label: tr('Target {target}/hr', { target }) } : undefined} />
        </ChartCard>
        <ChartCard
          title={tr('Defects by type')}
          subtitle={tr('{totalDefects} defects on failed pieces, all lines', { totalDefects })}
          table={{ head: [tr('Defect'), tr('Count')], rows: trends.defects_by_type.map((d) => [label(d.type), d.count]) }}
        >
          <RankBars rows={trends.defects_by_type.slice(0, 6).map((d) => ({ label: label(d.type), value: d.count }))} />
        </ChartCard>
      </div>
      <div className="grid grid-wide">
        <ChartCard title={tr('Inline defect rate')} subtitle={tr('Failed pieces as a share of pieces checked · limit {DEFECT_LIMIT}%', { DEFECT_LIMIT })} table={table(defectRate, '%')}>
          <LineChart labels={labels} fullLabels={full} series={defectRate} unit="%" refLine={{ value: DEFECT_LIMIT, label: tr('Limit {DEFECT_LIMIT}%', { DEFECT_LIMIT }) }} />
        </ChartCard>
        <ChartCard
          title={tr('Failed pieces by step')}
          subtitle={tr('The operation each failure was traced to, all lines')}
          table={{ head: [tr('Step'), tr('Failed pieces')], rows: trends.failures_by_operation.map((f) => [f.name, f.count]) }}
        >
          <RankBars rows={trends.failures_by_operation.slice(0, 6).map((f) => ({ label: f.name, value: f.count }))} />
        </ChartCard>
      </div>
      <ChartCard
        title={tr('Pieces out of spec at final check')}
        subtitle={tr('Share of measured pieces outside tolerance, per day · over {x}% fails the batch (red)', { x: 100 - BATCH_PASS })}
        table={table(outOfSpec, '%')}
      >
        <ColumnChart
          labels={labels}
          fullLabels={full}
          series={outOfSpec}
          unit="%"
          height={180}
          yMax={20}
          refLine={{ value: 100 - BATCH_PASS, label: tr('Batch fails above {x}%', { x: 100 - BATCH_PASS }) }}
          highlight={(_, __, v) => v > 100 - BATCH_PASS}
        />
      </ChartCard>
    </>
  )
}

function LineStatus({ line: l, date, hourly, canAsk }: { line: LineSummary; date: string; hourly?: LineOutput; canAsk: boolean }) {
  const tr = useTr()
  const target = l.target_per_hour ?? hourly?.last_hour.target_per_hour ?? null
  const counts = Object.fromEntries((hourly?.hours ?? []).map((h) => [h.hour, h.pieces]))
  const series: Series[] = [{ id: l.line_id, name: tr('Pieces'), color: 'var(--series-1)', values: HOURS.map((h) => counts[h] ?? null) }]
  const behind = (hourly?.hours ?? []).filter((h) => target && h.pieces < target * 0.8).length
  const over = l.defect_rate !== null && l.defect_rate > DEFECT_LIMIT
  return (
    <section className="card">
      <div className="card-head">
        <h2>
          {l.name} <span className="muted small">· {l.style_id ?? tr('no style')}</span>
        </h2>
        {over ? (
          <Pill tone="fail">{tr('Defects above {DEFECT_LIMIT}%', { DEFECT_LIMIT })}</Pill>
        ) : behind ? (
          <Pill tone="check">{tr('{behind} h under 80% of target', { behind })}</Pill>
        ) : (
          <Pill tone="pass">{tr('On track')}</Pill>
        )}
      </div>
      {hourly && hourly.hours.length > 0 ? (
        <>
          <p className="card-sub">{tr('{x} pieces in {n} h · hours under 80% of target are red', { x: formatNum(hourly.total), n: hourly.hours.length })}</p>
          <ColumnChart
            labels={HOURS.map(hourLabel)}
            series={series}
            height={150}
            refLine={target ? { value: target, label: tr('Target {target}/hr', { target }) } : undefined}
            highlight={(_, __, v) => Boolean(target) && v < (target as number) * 0.8}
          />
        </>
      ) : (
        <p className="card-sub">{tr('No hourly counts yet · planned rate {x} / hr', { x: l.planned_pieces_per_hour ?? l.pieces_per_hour ?? '—' })}</p>
      )}
      <table className="kv" style={{ marginTop: '0.5rem' }}>
        <tbody>
          <tr>
            <th>{tr('Bottleneck')}</th>
            <td>
              {l.bottleneck_operation ?? '—'}
              {l.efficiency !== null && <span className="muted small">{' '}{tr('· line {x} balanced', { x: formatPct(Math.round(l.efficiency * 100)) })}</span>}
            </td>
          </tr>
          <tr>
            <th>{tr('Inline checks')}</th>
            <td>
              <span className={over ? 'text-fail' : undefined}>{l.defect_rate === null ? '—' : formatPct(l.defect_rate)}</span>
              <span className="muted small">{' '}{tr('· {failed} failed of {inspections}{x}{x2}', { failed: l.failed, inspections: l.inspections, x: l.top_defect ? ` ${tr('· mostly {x}', { x: label(l.top_defect) })}` : '', x2: l.top_defect_operation ? ` ${tr('at {top_defect_operation}', { top_defect_operation: l.top_defect_operation })}` : '' })}</span>
            </td>
          </tr>
          <tr>
            <th>{tr('Final check')}</th>
            <td>
              {l.batch_pass_rate === null ? '—' : formatPct(l.batch_pass_rate)}
              <span className="muted small">{' '}{l.batches === 1 ? tr('· 1 batch') : tr('· {n} batches', { n: l.batches })}{l.batches_failed.length > 0 && ` ${tr('· failed {x}', { x: l.batches_failed.join(', ') })}`}</span>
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
  const tr = useTr()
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
          {busy ? tr('Looking…') : tr('Find the cause of the defects')}
        </button>
        <ErrorNote error={error} />
      </div>
    )
  }
  const top = report.causes[0]
  return (
    <div className="why" style={{ marginTop: '0.75rem' }}>
      <div className="step-kind">{tr('Most likely cause')}</div>
      <p style={{ margin: '0.1rem 0 0.25rem', fontWeight: 600 }}>{top ? top.title : report.summary}</p>
      {top && (
        <p className="small" style={{ margin: 0 }}>{tr('Next: {suggestion}', { suggestion: top.suggestion })}</p>
      )}
      <ul className="evidence">
        {report.evidence.map((e, i) => (
          <li key={i}>
            <b>{tr(e.source.replace(/_/g, ' '))}</b>
            <span>{e.text}</span>
          </li>
        ))}
      </ul>
      {report.causes.length > 1 && (
        <div style={{ marginTop: '0.6rem' }}>
          <div className="step-kind" style={{ marginBottom: '0.3rem' }}>{tr('All causes, by score')}</div>
          <RankBars rows={report.causes.map((c) => ({ label: c.title, value: c.score }))} format={(v) => v.toFixed(1)} />
        </div>
      )}
    </div>
  )
}

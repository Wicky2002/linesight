/**
 * Small SVG charts, no chart library. Rules (from the data-viz guide):
 * - colour follows the entity (L1 is always series 1), never its rank; text never wears a series colour
 * - 2px lines, columns <= 24px with a 4px rounded data end and a square baseline, hairline grid
 * - one y-axis per chart; a reference line (target, limit) is dashed and labelled
 * - a legend for 2+ series, end labels for <= 4; a tooltip on hover/focus; every chart has a table view
 */
import { useTr } from '../i18n'
import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { niceTicks, formatNum } from './chartMath'

export type Series = { id: string; name: string; color: string; values: (number | null)[] }
export type RefLine = { value: number; label: string }


function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null)
  const [w, setW] = useState(0)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver((entries) => setW(Math.floor(entries[0].contentRect.width)))
    ro.observe(el)
    setW(Math.floor(el.getBoundingClientRect().width))
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

type Tip = { x: number; y: number; title: string; rows: { color?: string; name: string; value: string }[] }

function Tooltip({ tip, width }: { tip: Tip | null; width: number }) {
  if (!tip) return null
  const left = Math.min(Math.max(tip.x + 12, 0), Math.max(width - 170, 0))
  return (
    <div className="chart-tooltip" style={{ left, top: Math.max(tip.y - 10, 0) }} role="status">
      <div className="tt-title">{tip.title}</div>
      {tip.rows.map((r, i) => (
        <div className="tt-row" key={i}>
          {r.color && <span className="tt-key" style={{ background: r.color }} />}
          <span className="tt-val">{r.value}</span>
          <span className="tt-name">{r.name}</span>
        </div>
      ))}
    </div>
  )
}

export function Legend({ series, refLine, kind = 'line' }: { series: Pick<Series, 'id' | 'name' | 'color'>[]; refLine?: RefLine; kind?: 'line' | 'rect' }) {
  return (
    <div className="legend">
      {series.map((s) => (
        <span className="legend-item" key={s.id}>
          <span className={kind === 'line' ? 'legend-line' : 'legend-rect'} style={{ background: s.color }} />
          {s.name}
        </span>
      ))}
      {refLine && (
        <span className="legend-item">
          <span className="legend-ref" />
          {refLine.label}
        </span>
      )}
    </div>
  )
}

const M = { top: 10, right: 44, bottom: 24, left: 40 }

function YAxis({ ticks, y, width, fmt }: { ticks: number[]; y: (v: number) => number; width: number; fmt: (v: number) => string }) {
  return (
    <g>
      {ticks.map((t) => (
        <g key={t}>
          <line className={t === 0 ? 'axis-line' : 'grid-line'} x1={M.left} x2={width - M.right} y1={y(t)} y2={y(t)} />
          <text className="tick" x={M.left - 6} y={y(t)} dy="0.32em" textAnchor="end">
            {fmt(t)}
          </text>
        </g>
      ))}
    </g>
  )
}

function XLabels({ labels, x, height, every }: { labels: string[]; x: (i: number) => number; height: number; every: number }) {
  // Every `every`-th label, plus the last one; drop the one before the last if they'd touch.
  const shown = labels.map((_, i) => i).filter((i) => i % every === 0)
  const last = labels.length - 1
  if (shown[shown.length - 1] !== last) {
    if (last - shown[shown.length - 1] < every * 0.75) shown.pop()
    shown.push(last)
  }
  return (
    <g>
      {shown.map((i) => (
        <text key={i} className="tick" x={x(i)} y={height - 6} textAnchor="middle">
          {labels[i]}
        </text>
      ))}
    </g>
  )
}

function RefMark({ refLine, y, width }: { refLine?: RefLine; y: (v: number) => number; width: number }) {
  if (!refLine) return null
  return (
    <g>
      <line className="ref-line" x1={M.left} x2={width - M.right} y1={y(refLine.value)} y2={y(refLine.value)} />
      <text className="ref-label" x={width - M.right + 4} y={y(refLine.value)} dy="0.32em">
        {formatNum(refLine.value)}
      </text>
    </g>
  )
}

type Common = {
  labels: string[]
  /** long label for tooltips and the table, e.g. "Tue 9 Dec" */
  fullLabels?: string[]
  series: Series[]
  height?: number
  unit?: string
  yMax?: number
  refLine?: RefLine
  format?: (v: number) => string
}

/** Lines over time with a crosshair tooltip. Nulls leave a gap (a closed day). */
export function LineChart({ labels, fullLabels, series, height = 220, unit = '', yMax, refLine, format = formatNum, area }: Common & { area?: boolean }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const all = series.flatMap((s) => s.values.filter((v): v is number => v !== null))
  const ticks = niceTicks(Math.max(yMax ?? 0, refLine?.value ?? 0, ...all, 1))
  const top = ticks[ticks.length - 1]
  const n = labels.length
  const x = useCallback((i: number) => M.left + (n <= 1 ? 0 : (i / (n - 1)) * (width - M.left - M.right)), [n, width])
  const y = (v: number) => M.top + (1 - v / top) * (height - M.top - M.bottom)

  function onMove(e: React.PointerEvent<SVGRectElement>) {
    const box = e.currentTarget.getBoundingClientRect()
    const px = e.clientX - box.left + M.left
    const i = Math.round(((px - M.left) / (width - M.left - M.right)) * (n - 1))
    setHover(Math.max(0, Math.min(n - 1, i)))
  }

  const tip: Tip | null =
    hover === null
      ? null
      : {
          x: x(hover),
          y: M.top,
          title: (fullLabels ?? labels)[hover],
          rows: series.map((s) => ({ color: s.color, name: s.name, value: s.values[hover] === null ? '—' : `${format(s.values[hover] as number)}${unit}` })),
        }

  return (
    <div className="chart" ref={ref}>
      {series.length > 1 && <Legend series={series} refLine={refLine} />}
      {series.length === 1 && refLine && <Legend series={[]} refLine={refLine} />}
      {width > 0 && (
        <svg height={height} role="img" aria-label={series.map((s) => s.name).join(', ')}>
          <YAxis ticks={ticks} y={y} width={width} fmt={format} />
          <XLabels labels={labels} x={x} height={height} every={Math.max(1, Math.ceil(n / Math.max(2, Math.floor(width / 70))))} />
          <RefMark refLine={refLine} y={y} width={width} />
          {series.map((s) => {
            const segs: string[] = []
            let cur = ''
            s.values.forEach((v, i) => {
              if (v === null) {
                if (cur) segs.push(cur)
                cur = ''
              } else cur += `${cur ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
            })
            if (cur) segs.push(cur)
            return (
              <g key={s.id}>
                {area &&
                  segs.map((d, k) => {
                    const pts = d.slice(1).split(/[ML]/).map((p) => p.split(',')[0])
                    return <path key={`a${k}`} d={`${d}L${pts[pts.length - 1]},${y(0)}L${pts[0]},${y(0)}Z`} style={{ fill: s.color, opacity: 'var(--area-opacity)' }} />
                  })}
                {segs.map((d, k) => (
                  <path key={k} d={d} fill="none" style={{ stroke: s.color }} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
                ))}
              </g>
            )
          })}
          {/* end labels on the last real value (<= 4 series) */}
          {series.length <= 4 &&
            series.map((s) => {
              let i = s.values.length - 1
              while (i >= 0 && s.values[i] === null) i--
              if (i < 0) return null
              return (
                <g key={s.id}>
                  <circle className="dot" cx={x(i)} cy={y(s.values[i] as number)} r={4} style={{ fill: s.color }} />
                  <text className="end-label" x={x(i) + 7} y={y(s.values[i] as number)} dy="0.32em">
                    {format(s.values[i] as number)}
                  </text>
                </g>
              )
            })}
          {hover !== null && (
            <g>
              <line className="crosshair" x1={x(hover)} x2={x(hover)} y1={M.top} y2={height - M.bottom} />
              {series.map((s) =>
                s.values[hover] === null ? null : (
                  <circle key={s.id} className="dot" cx={x(hover)} cy={y(s.values[hover] as number)} r={4} style={{ fill: s.color }} />
                ),
              )}
            </g>
          )}
          <rect
            className="hit"
            x={M.left}
            y={0}
            width={Math.max(width - M.left - M.right, 0)}
            height={height - M.bottom}
            onPointerMove={onMove}
            onPointerLeave={() => setHover(null)}
          />
        </svg>
      )}
      <Tooltip tip={tip} width={width} />
    </div>
  )
}

/** Columns (grouped when there are several series), each with its own hover tooltip. */
export function ColumnChart({
  labels,
  fullLabels,
  series,
  height = 200,
  unit = '',
  yMax,
  refLine,
  format = formatNum,
  highlight,
  integer,
}: Common & { highlight?: (seriesId: string, i: number, v: number) => boolean; /** counts: whole-number ticks */ integer?: boolean }) {
  const tr = useTr()
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<{ s: number; i: number } | null>(null)
  const all = series.flatMap((s) => s.values.filter((v): v is number => v !== null))
  const ticks = niceTicks(Math.max(yMax ?? 0, refLine?.value ?? 0, ...all, 1), 4, integer)
  const top = ticks[ticks.length - 1]
  const n = labels.length
  const band = (width - M.left - M.right) / Math.max(n, 1)
  const gap = 2
  const barW = Math.max(2, Math.min(24, (band * 0.7 - gap * (series.length - 1)) / series.length))
  const groupW = barW * series.length + gap * (series.length - 1)
  const x = (i: number) => M.left + band * i + band / 2
  const y = (v: number) => M.top + (1 - v / top) * (height - M.top - M.bottom)
  const base = y(0)

  const tip: Tip | null = hover
    ? {
        x: x(hover.i),
        y: y(series[hover.s].values[hover.i] ?? 0) - 40,
        title: (fullLabels ?? labels)[hover.i],
        rows: series.map((s) => ({ color: s.color, name: s.name, value: s.values[hover.i] === null ? '—' : `${format(s.values[hover.i] as number)}${unit}` })),
      }
    : null

  return (
    <div className="chart" ref={ref}>
      {series.length > 1 ? <Legend series={series} refLine={refLine} kind="rect" /> : refLine && <Legend series={[]} refLine={refLine} />}
      {width > 0 && (
        <svg height={height} role="img" aria-label={series.map((s) => s.name).join(', ')}>
          <YAxis ticks={ticks} y={y} width={width} fmt={format} />
          <XLabels labels={labels} x={x} height={height} every={Math.max(1, Math.ceil(n / Math.max(2, Math.floor(width / 56))))} />
          {series.map((s, si) =>
            s.values.map((v, i) => {
              if (v === null) return null
              const bx = x(i) - groupW / 2 + si * (barW + gap)
              const by = y(v)
              const h = Math.max(base - by, 0)
              const r = Math.min(4, h, barW / 2)
              const d = `M${bx},${base}V${by + r}Q${bx},${by} ${bx + r},${by}H${bx + barW - r}Q${bx + barW},${by} ${bx + barW},${by + r}V${base}Z`
              const hot = highlight?.(s.id, i, v)
              return (
                <path
                  key={`${s.id}-${i}`}
                  d={h > 0 ? d : `M${bx},${base}H${bx + barW}`}
                  className={`bar ${hover && hover.i !== i ? 'bar-dim' : ''}`}
                  style={{ fill: hot ? 'var(--fail-mark)' : s.color, stroke: h > 0 ? undefined : s.color }}
                />
              )
            }),
          )}
          <RefMark refLine={refLine} y={y} width={width} />
          {labels.map((_, i) => (
            <rect
              key={i}
              className="hit"
              x={x(i) - band / 2}
              y={M.top}
              width={band}
              height={height - M.top - M.bottom}
              tabIndex={0}
              aria-label={`${(fullLabels ?? labels)[i]}: ${series.map((s) => `${s.name} ${s.values[i] ?? tr('none')}`).join(', ')}`}
              onPointerEnter={() => setHover({ s: 0, i })}
              onFocus={() => setHover({ s: 0, i })}
              onPointerLeave={() => setHover(null)}
              onBlur={() => setHover(null)}
            />
          ))}
        </svg>
      )}
      <Tooltip tip={tip} width={width} />
    </div>
  )
}

export type RankRow = { label: string; value: number; note?: string }

/** Ranked horizontal bars, value at the tip. One series, one colour. */
export function RankBars({ rows, unit = '', format = formatNum, max }: { rows: RankRow[]; unit?: string; format?: (v: number) => string; max?: number }) {
  const tr = useTr()
  const top = max ?? Math.max(...rows.map((r) => r.value), 1)
  if (!rows.length) return <div className="chart-empty" style={{ height: 80 }}>{tr('Nothing in this period')}</div>
  return (
    <div className="hbars">
      {rows.map((r) => (
        <div className="hbar-row" key={r.label} title={`${r.label}: ${format(r.value)}${unit}${r.note ? ` · ${r.note}` : ''}`}>
          <span className="hbar-label">{r.label}</span>
          <span className="hbar-track">
            <span className="hbar-fill" style={{ width: `${(r.value / top) * 100}%` }} />
          </span>
          <span className="hbar-value">
            {format(r.value)}
            {unit}
            {r.note && <span className="muted small"> · {r.note}</span>}
          </span>
        </div>
      ))}
    </div>
  )
}

/** 12-ish point trend for a stat tile: de-emphasised line, current point in the accent. */
export function Sparkline({ values, height = 28 }: { values: (number | null)[]; height?: number }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const vals = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] !== null)
  if (vals.length < 2) return <div ref={ref} style={{ height }} />
  const lo = Math.min(...vals.map((p) => p[1]))
  const hi = Math.max(...vals.map((p) => p[1]))
  const x = (i: number) => 2 + (i / (values.length - 1)) * (width - 6)
  const y = (v: number) => 3 + (hi === lo ? 0.5 : 1 - (v - lo) / (hi - lo)) * (height - 6)
  const d = vals.map(([i, v], k) => `${k ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('')
  const [li, lv] = vals[vals.length - 1]
  return (
    <div ref={ref} className="stat-spark" aria-hidden>
      {width > 0 && (
        <svg width={width} height={height}>
          <path d={d} fill="none" stroke="var(--axis)" strokeWidth={1.5} strokeLinejoin="round" />
          <circle cx={x(li)} cy={y(lv)} r={3} fill="var(--accent)" />
        </svg>
      )}
    </div>
  )
}

/** A chart card with a "Table" toggle, so no value is reachable only by hovering. */
export function ChartCard({
  title,
  subtitle,
  aside,
  table,
  children,
}: {
  title: string
  subtitle?: ReactNode
  aside?: ReactNode
  table?: { head: string[]; rows: (string | number)[][] }
  children: ReactNode
}) {
  const tr = useTr()
  const [asTable, setAsTable] = useState(false)
  return (
    <section className="card">
      <div className="card-head">
        <h2>{title}</h2>
        <div className="row" style={{ gap: '0.5rem' }}>
          {aside}
          {table && (
            <button className="link-btn" onClick={() => setAsTable((t) => !t)} aria-pressed={asTable}>
              {asTable ? tr('Chart') : tr('Table')}
            </button>
          )}
        </div>
      </div>
      {subtitle && <p className="card-sub">{subtitle}</p>}
      {asTable && table ? (
        <div className="table-wrap" style={{ maxHeight: 280, overflowY: 'auto' }}>
          <table>
            <thead>
              <tr>
                {table.head.map((h, i) => (
                  <th key={h} className={i ? 'num' : undefined}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((r, i) => (
                <tr key={i}>
                  {r.map((c, j) => (
                    <td key={j} className={j ? 'num' : undefined}>
                      {c}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        children
      )}
    </section>
  )
}

/** A segmented control for filters (date range, line). */
export function Segmented<T extends string | number>({ options, value, onChange, label }: { options: { value: T; label: string }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

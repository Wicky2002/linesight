/**
 * Shared building blocks for every module screen. Keep module-specific UI in the
 * page files so parallel PRs don't collide here.
 */
import { useState, type ReactNode } from 'react'
import { UploadIcon } from './icons'
import { fileSize, useObjectUrl } from './helpers'
import type { Source } from '../api/client'
import { Sparkline } from './charts'

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  )
}

export function Card({ title, children, aside }: { title?: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="card">
      {(title || aside) && (
        <div className="card-head">
          {title && <h2>{title}</h2>}
          {aside}
        </div>
      )}
      {children}
    </section>
  )
}

export type Tone = 'pass' | 'fail' | 'check' | 'info' | 'neutral'

export function Pill({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`pill pill-${tone}`}>{children}</span>
}

/** Maps the backend's pass / fail / check_by_hand verdicts to a pill. */
export function Verdict({ value }: { value: string }) {
  const v = value.toLowerCase()
  if (v === 'pass') return <Pill tone="pass">Pass</Pill>
  if (v === 'fail') return <Pill tone="fail">Fail</Pill>
  if (v.includes('check')) return <Pill tone="check">Check by hand</Pill>
  if (v === 'measuring') return <Pill>Measuring</Pill>
  return <Pill>{value}</Pill>
}

export function SourceBadge({ source }: { source: Source | null }) {
  if (source !== 'mock') return null
  return (
    <span className="pill pill-check" title="The endpoint isn't available yet, so this is a sample response from docs/api-examples/">
      Sample data
    </span>
  )
}

export function ErrorNote({ error }: { error: string | null }) {
  if (!error) return null
  return (
    <p className="error" role="alert">
      {error}
    </p>
  )
}

export function Spinner({ label = 'Working…' }: { label?: string }) {
  return (
    <span className="spinner" role="status">
      <span className="spinner-dot" aria-hidden /> {label}
    </span>
  )
}

export type Delta = { pct: number | null; goodWhenUp: boolean; vs: string }

/** KPI tile: label, value (+unit), optional change vs a named period, hint and sparkline. */
export function Stat({
  label,
  value,
  unit,
  hint,
  tone,
  delta,
  trend,
}: {
  label: string
  value: ReactNode
  unit?: string
  hint?: ReactNode
  tone?: Tone
  delta?: Delta
  trend?: (number | null)[]
}) {
  return (
    <div className={`stat ${tone ? `stat-${tone}` : ''}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">
        {value}
        {unit && <span className="stat-unit">{unit}</span>}
      </div>
      {delta && <DeltaText {...delta} />}
      {hint && <div className="stat-hint">{hint}</div>}
      {trend && <Sparkline values={trend} />}
    </div>
  )
}

function DeltaText({ pct, goodWhenUp, vs }: Delta) {
  if (pct === null) return <span className="stat-delta delta-flat">no earlier data</span>
  const flat = Math.abs(pct) < 0.5
  const good = flat ? null : pct > 0 === goodWhenUp
  const cls = flat ? 'delta-flat' : good ? 'delta-good' : 'delta-bad'
  const arrow = flat ? '→' : pct > 0 ? '▲' : '▼'
  return (
    <span className={`stat-delta ${cls}`}>
      <span aria-hidden>{arrow}</span>
      {flat ? 'no change' : `${Math.abs(pct).toFixed(1)}%`}
      <span className="muted" style={{ fontWeight: 400 }}>
        {' '}
        vs {vs}
      </span>
    </span>
  )
}

/** A drop zone for one or more files: click to choose, or drag them onto it. */
export function DropZone({
  accept,
  multiple = false,
  hint,
  files,
  onFiles,
}: {
  accept: string
  multiple?: boolean
  hint: string
  files: File[]
  onFiles: (files: File[]) => void
}) {
  const [over, setOver] = useState(false)
  const kind = accept.startsWith('video') ? 'video' : multiple ? 'photos' : 'photo'
  return (
    <div
      className={`dropzone ${over ? 'over' : ''} ${files.length ? 'has-file' : ''}`}
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        const dropped = Array.from(e.dataTransfer.files)
        if (dropped.length) onFiles(multiple ? dropped : dropped.slice(0, 1))
      }}
    >
      <input type="file" accept={accept} multiple={multiple} onChange={(e) => onFiles(Array.from(e.target.files ?? []))} />
      <UploadIcon size={18} />
      {files.length === 0 ? (
        <span>
          <strong>Choose a {kind}</strong> <span className="muted">or drop it here · {hint}</span>
        </span>
      ) : files.length === 1 ? (
        <span>
          <strong>{files[0].name}</strong> <span className="muted">· {fileSize(files[0].size)} · click to change</span>
        </span>
      ) : (
        <span>
          <strong>{files.length} photos</strong> <span className="muted">· {fileSize(files.reduce((n, f) => n + f.size, 0))} · click to change</span>
        </span>
      )}
    </div>
  )
}

/** One file with an image/video preview. */
export function FileField({
  label,
  accept,
  file,
  onChange,
  hint = accept.startsWith('video') ? 'MP4, MOV or WebM' : 'JPG or PNG',
}: {
  label: string
  accept: string
  file: File | null
  onChange: (f: File | null) => void
  hint?: string
}) {
  const url = useObjectUrl(file)
  return (
    <div className="file-field">
      <span className="field-label">{label}</span>
      <DropZone accept={accept} hint={hint} files={file ? [file] : []} onFiles={(f) => onChange(f[0] ?? null)} />
      {file && url && file.type.startsWith('image/') && <img src={url} alt={file.name} className="preview" />}
      {file && url && file.type.startsWith('video/') && <video src={url} className="preview" controls muted />}
    </div>
  )
}

export type Bar = { label: string; value: number; highlight?: boolean; note?: string }

/** Simple horizontal bar chart; `target` draws a dashed line (e.g. takt time). */
export function HBars({ bars, unit = '', max, target, targetLabel }: { bars: Bar[]; unit?: string; max?: number; target?: number; targetLabel?: string }) {
  const top = max ?? Math.max(target ?? 0, ...bars.map((b) => b.value)) * 1.1
  return (
    <div className="hbars">
      {bars.map((b) => (
        <div className="hbar-row" key={b.label}>
          <span className="hbar-label">{b.label}</span>
          <span className="hbar-track">
            <span className={`hbar-fill ${b.highlight ? 'hbar-hot' : ''}`} style={{ width: `${(b.value / top) * 100}%` }} />
            {target !== undefined && <span className="hbar-target" style={{ left: `${(target / top) * 100}%` }} title={targetLabel} />}
          </span>
          <span className="hbar-value">
            {b.value.toFixed(2)}
            {unit}
            {b.note && <span className="muted"> · {b.note}</span>}
          </span>
        </div>
      ))}
      {target !== undefined && targetLabel && (
        <p className="muted small">
          <span className="legend-target" /> {targetLabel}: {target.toFixed(2)}
          {unit}
        </p>
      )}
    </div>
  )
}

export function Placeholder({ issue, what }: { issue: number; what: string }) {
  return (
    <Card>
      <p className="muted">
        {what} lands in issue{' '}
        <a href={`https://github.com/Wicky2002/linesight/issues/${issue}`} target="_blank" rel="noreferrer">
          #{issue}
        </a>
        .
      </p>
    </Card>
  )
}

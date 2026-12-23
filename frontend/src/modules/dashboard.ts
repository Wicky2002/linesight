/**
 * Manager dashboard (issue #23).
 *
 * Asks for `GET /dashboard/summary?date=` first (proposed). Until that exists it builds the
 * summary from endpoints that already work: inspections (defect rate per line) and pending
 * approvals. Line speed, bottleneck and batch pass rate then come from the sample, and the
 * screen marks those tiles as sample data.
 */
import { apiFetch, apiOrMock, shouldUseMock } from '../api/client'
import sample from '@examples/dashboard-summary.json'

export type LineSummary = {
  line_id: string
  name: string
  style_id?: string
  pieces_per_hour: number | null
  target_per_hour: number | null
  efficiency: number | null
  /** 'counter' = hourly counts supervisors recorded; 'plan' = the approved line plan's rate */
  output_source?: 'counter' | 'plan' | null
  planned_pieces_per_hour?: number | null
  pieces_today?: number | null
  hours_counted?: number
  bottleneck_operation_id: string | null
  bottleneck_operation: string | null
  inspections: number
  failed: number
  defect_rate: number | null
  top_defect: string | null
  top_defect_operation?: string | null
  batches: number
  batch_pass_rate: number | null
  batches_failed: string[]
}

export type DashboardSummary = {
  date: string
  updated_at: string
  pending_approvals: number
  lines: LineSummary[]
}

/** Which parts of the summary came from the real API. */
export type DashboardSources = { quality: boolean; approvals: boolean; production: boolean }

type InspectionRow = { line_id: string; result: string; defects?: { type: string }[] }

/** Factory day in Sri Lanka time, YYYY-MM-DD (matches the backend's `date` fields). */
export function factoryDay(offsetDays = 0, now = new Date()): string {
  const d = new Date(now.getTime() + offsetDays * 86_400_000)
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Colombo' }).format(d)
}

/** Defect rate and top defect per line from a day's inspections. check_by_hand doesn't count as failed. */
export function summarizeInspections(rows: InspectionRow[]): Record<string, Pick<LineSummary, 'inspections' | 'failed' | 'defect_rate' | 'top_defect'>> {
  const out: Record<string, Pick<LineSummary, 'inspections' | 'failed' | 'defect_rate' | 'top_defect'>> = {}
  const counts: Record<string, Record<string, number>> = {}
  for (const r of rows) {
    const s = (out[r.line_id] ??= { inspections: 0, failed: 0, defect_rate: 0, top_defect: null })
    s.inspections += 1
    if (r.result === 'fail') s.failed += 1
    for (const d of r.defects ?? []) {
      const c = (counts[r.line_id] ??= {})
      c[d.type] = (c[d.type] ?? 0) + 1
    }
  }
  for (const [line, s] of Object.entries(out)) {
    s.defect_rate = s.inspections ? Math.round((s.failed / s.inspections) * 1000) / 10 : null
    const c = counts[line] ?? {}
    s.top_defect = Object.keys(c).sort((a, b) => c[b] - c[a])[0] ?? null
  }
  return out
}

const sampleSummary = sample as DashboardSummary

export async function loadDashboard(date: string): Promise<{ data: DashboardSummary; sources: DashboardSources }> {
  try {
    const data = await apiFetch<DashboardSummary>(`/dashboard/summary?date=${date}`)
    return { data, sources: { quality: true, approvals: true, production: true } }
  } catch (err) {
    if (!shouldUseMock(err)) throw err
  }

  const [insp, approvals] = await Promise.all([
    apiOrMock<InspectionRow[]>(`/quality/inspections?date=${date}&limit=200`, {}, () => []),
    apiOrMock<unknown[]>('/approvals?status=pending', {}, () => Array.from({ length: sampleSummary.pending_approvals })),
  ])
  const quality = insp.source === 'api'
  const perLine = summarizeInspections(insp.data)

  const lines = sampleSummary.lines.map((l) => {
    const q = perLine[l.line_id]
    if (!quality) return l
    return {
      ...l,
      inspections: q?.inspections ?? 0,
      failed: q?.failed ?? 0,
      defect_rate: q?.defect_rate ?? null,
      top_defect: q?.top_defect ?? null,
      top_defect_operation: null,
    }
  })

  return {
    data: { date, updated_at: new Date().toISOString(), pending_approvals: approvals.data.length, lines },
    sources: { quality, approvals: approvals.source === 'api', production: false },
  }
}

export type DayTotals = {
  pieces: number
  per_hour: number | null
  inspections: number
  failed: number
  defect_rate: number | null
  batches: number
  batch_pass_rate: number | null
}

export type Trends = {
  /** True when some of the output in this period is the seeded sample, not counted by a supervisor. */
  sample_output?: boolean
  from: string
  to: string
  days: number
  lines: string[]
  target_per_hour: Record<string, number | null>
  series: { date: string; weekday: number; lines: Record<string, DayTotals> }[]
  totals: { current: DayTotals; previous: DayTotals; by_line: Record<string, DayTotals>; previous_by_line: Record<string, DayTotals> }
  defects_by_type: { type: string; count: number }[]
  failures_by_operation: { operation_id: string; name: string; count: number }[]
}

/** Daily numbers for the dashboard charts (real API only: charts of sample data would mislead). */
export function loadTrends(days: number, end: string): Promise<Trends> {
  return apiFetch<Trends>(`/dashboard/trends?days=${days}&end=${end}`)
}

/** Sundays are closed: drop them from day-by-day charts so lines don't dip to zero. */
export function workingDays(t: Trends): Trends['series'] {
  return t.series.filter((d) => d.weekday !== 6)
}

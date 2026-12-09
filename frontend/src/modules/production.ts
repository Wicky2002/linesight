/**
 * Production data the manager's workflows use: hourly piece counts, orders and their
 * forecast, the cause finder, line styles and time study tasks. All real API, no samples.
 */
import { apiFetch, json } from '../api/client'

export type OutputHour = { hour: number; pieces: number }
export type VsTarget = {
  line_id: string
  hours: number
  target_per_hour: number | null
  per_hour: number | null
  pct_of_target: number | null
  window: number[]
  reason?: string
}
export type LineOutput = { line_id: string; date: string; hours: OutputHour[]; total: number; last_hour: VsTarget }

export type Risk = 'late' | 'tight' | 'on_track'
export type Forecast = {
  order_id: string
  style_id: string
  buyer?: string
  quantity: number
  due_date: string
  good_done: number
  remaining: number
  pieces_per_day: number | null
  pass_rate_used: number | null
  projected_finish: string | null
  slack_days: number | null
  risk: Risk
  why: string
  trend?: { recent: number | null; baseline: number | null; direction: string }
}

export type Evidence = { source: string; text: string }
export type Cause = { cause: string; title: string; why: string; suggestion: string; score: number }
export type CauseReport = {
  status: string
  line_id: string
  date: string
  operation_id?: string
  operation?: string
  summary: string
  evidence: Evidence[]
  causes: Cause[]
}

export type Line = { id: string; name: string; current_style_id?: string; workers?: number }
export type StudyTask = {
  id: string
  style_id: string
  line_id: string
  operation_id: string
  operation?: string
  due_date: string
  status: string
}

export const HOURS = [8, 9, 10, 11, 12, 13, 14, 15]

export const RISK_TEXT: Record<Risk, string> = { late: 'Late', tight: 'Tight', on_track: 'On track' }

export const listOutput = (date: string) => apiFetch<LineOutput[]>(`/output?date=${date}`)
export const recordOutput = (line_id: string, hour: number, pieces: number, date?: string) =>
  apiFetch<{ vs_target: VsTarget }>('/output', json({ line_id, hour, pieces, ...(date ? { date } : {}) }))
export const listForecasts = () => apiFetch<Forecast[]>('/orders/forecast')
export type NewOrder = {
  id: string
  style_id: string
  buyer: string
  quantity: number
  due_date: string
  line_ids: string[]
  good_pieces_before: number
}
export const saveOrder = (o: NewOrder) => apiFetch<unknown>('/orders', json(o))
export const findCauses = (line_id: string, date: string) =>
  apiFetch<CauseReport>(`/insights/causes?line_id=${encodeURIComponent(line_id)}&date=${date}`)
export const listLines = () => apiFetch<Line[]>('/lines')
export const startStyle = (line_id: string, style_id: string) =>
  apiFetch<Line>(`/lines/${encodeURIComponent(line_id)}/style`, { method: 'PUT', body: JSON.stringify({ style_id }) })
export type StyleRow = { id: string; name: string; buyer?: string }
export const listStyles = () => apiFetch<StyleRow[]>('/styles')
export const listStudyTasks = () => apiFetch<StudyTask[]>('/time-study-tasks')

/** Hour 8 → "08:00". */
export const hourLabel = (h: number) => `${String(h).padStart(2, '0')}:00`

/** The first hour of the shift that has no count yet (or the last hour when all are in). */
export function nextHour(hours: OutputHour[]): number {
  const done = new Set(hours.map((h) => h.hour))
  return HOURS.find((h) => !done.has(h)) ?? HOURS[HOURS.length - 1]
}

/** Below 80 % of target = behind (same number as the example rebalance workflow). */
export function isBehind(pieces: number, target: number | null | undefined): boolean {
  return Boolean(target) && pieces < (target as number) * 0.8
}

/** Pure helpers for the charts (kept apart so they can be unit tested). */

import { dateLocale } from '../i18n'

/** 0 and 3–5 round steps up to at least `max`: 0, 20, 40, 60. */
export function niceTicks(max: number, count = 4, integer = false): number[] {
  if (!(max > 0)) return [0, 1]
  const raw = max / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  let step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag
  if (integer) step = Math.max(1, Math.ceil(step))
  const ticks: number[] = []
  for (let t = 0; t < max + step * 0.999; t += step) ticks.push(Number(t.toFixed(10)))
  return ticks
}

/** 1284 → "1,284"; 12_900 → "12.9K"; 3.14159 → "3.1". */
export function formatNum(v: number): string {
  if (Math.abs(v) >= 10_000) return `${(v / 1000).toFixed(v >= 100_000 ? 0 : 1).replace(/\.0$/, '')}K`
  if (Number.isInteger(v)) return v.toLocaleString('en-US')
  return v.toFixed(Math.abs(v) < 10 ? 1 : 0).replace(/\.0$/, '')
}

export const formatPct = (v: number) => `${formatNum(v)}%`

/** Relative change of `cur` against `prev`, as a signed percentage (null when there is no base). */
export function delta(cur: number | null | undefined, prev: number | null | undefined): number | null {
  if (cur == null || prev == null || prev === 0) return null
  return ((cur - prev) / Math.abs(prev)) * 100
}

/** "2026-12-09" → "9 Dec" (short) or "Tue 9 Dec" (long). */
export function dayLabel(iso: string, long = false): string {
  const d = new Date(`${iso}T00:00:00`)
  return d.toLocaleDateString(dateLocale() ?? 'en-GB', long ? { weekday: 'short', day: 'numeric', month: 'short' } : { day: 'numeric', month: 'short' })
}

/** Categorical slots, fixed order. Lines get them by id so a filter never repaints a line. */
export const SERIES_COLORS = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)']
export function colorFor(id: string, all: string[]): string {
  const i = all.indexOf(id)
  return SERIES_COLORS[i >= 0 ? i % SERIES_COLORS.length : 0]
}

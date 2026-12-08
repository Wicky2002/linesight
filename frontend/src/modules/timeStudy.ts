/** Time study API (issue #4) + local SMV maths for sample-data mode (mirrors issue #2). */
import { apiOrMock, type Result } from '../api/client'
import sample from '@examples/time-study.json'

export type WorkElement = { name: string; duration_s: number }

export type Cycle = {
  index: number
  start_s: number
  end_s: number
  duration_s: number
  flag: 'slow' | 'fast' | null
  flag_reason?: string | null
  excluded: boolean
  elements: WorkElement[]
}

export type TimeStudy = {
  id: string
  style_id: string
  operation: string
  video_seconds: number
  fps: number
  rating_pct: number
  allowance_pct: number
  cycles: Cycle[]
  observed_time_s: number
  basic_time_s: number
  smv_min: number
  median_cycle_s: number
  check_by_hand: boolean
  confidence: number
  model: string
  notes?: string
}

export type TimeStudyInput = {
  video: File
  operation: string
  styleId: string
  fps: number
  ratingPct: number
  allowancePct: number
}

/** Unusual = more than this far from the median cycle. Keep in step with the backend default. */
export const FLAG_THRESHOLD = 0.25

export function median(xs: number[]): number {
  if (xs.length === 0) return 0
  const s = [...xs].sort((a, b) => a - b)
  const m = Math.floor(s.length / 2)
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}

/** SMV = mean(accepted cycles) × rating × (1 + allowance), in minutes. */
export function recompute(study: TimeStudy, changes: { excluded?: number[]; ratingPct?: number; allowancePct?: number }): TimeStudy {
  const excluded = new Set(changes.excluded ?? study.cycles.filter((c) => c.excluded).map((c) => c.index))
  const rating = changes.ratingPct ?? study.rating_pct
  const allowance = changes.allowancePct ?? study.allowance_pct
  const med = median(study.cycles.map((c) => c.duration_s))
  const cycles = study.cycles.map((c) => {
    const off = med ? (c.duration_s - med) / med : 0
    const flag = Math.abs(off) > FLAG_THRESHOLD ? (off > 0 ? 'slow' : 'fast') : null
    return { ...c, excluded: excluded.has(c.index), flag: flag as Cycle['flag'] }
  })
  const kept = cycles.filter((c) => !c.excluded).map((c) => c.duration_s)
  const observed = kept.length ? kept.reduce((a, b) => a + b, 0) / kept.length : 0
  const basic = observed * (rating / 100)
  return {
    ...study,
    cycles,
    rating_pct: rating,
    allowance_pct: allowance,
    median_cycle_s: med,
    observed_time_s: round(observed, 2),
    basic_time_s: round(basic, 2),
    smv_min: round((basic * (1 + allowance / 100)) / 60, 3),
  }
}

const round = (n: number, d: number) => Math.round(n * 10 ** d) / 10 ** d

const sampleStudy = sample as TimeStudy

export function runTimeStudy(input: TimeStudyInput): Promise<Result<TimeStudy>> {
  const form = new FormData()
  form.append('video', input.video)
  form.append('operation', input.operation)
  form.append('style_id', input.styleId)
  form.append('fps', String(input.fps))
  form.append('rating_pct', String(input.ratingPct))
  form.append('allowance_pct', String(input.allowancePct))
  return apiOrMock<TimeStudy>('/time-study', { method: 'POST', body: form }, () =>
    recompute({ ...sampleStudy, operation: input.operation || sampleStudy.operation, fps: input.fps }, {
      ratingPct: input.ratingPct,
      allowancePct: input.allowancePct,
    }),
  )
}

export function updateTimeStudy(
  study: TimeStudy,
  changes: { excluded: number[]; ratingPct: number; allowancePct: number },
): Promise<Result<TimeStudy>> {
  const body = { excluded_cycles: changes.excluded, rating_pct: changes.ratingPct, allowance_pct: changes.allowancePct }
  return apiOrMock<TimeStudy>(`/time-study/${study.id}`, { method: 'PATCH', body: JSON.stringify(body) }, () =>
    recompute(study, changes),
  )
}

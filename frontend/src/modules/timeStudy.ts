/**
 * Time study API (issue #4) + local SMV maths for sample-data mode (mirrors issue #2).
 * Field names follow docs/data-model.md (time_studies): rating 1.10 = 110 %, allowance 0.15 = 15 %.
 */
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
  operation_id: string
  operation?: string
  line_id: string
  fps: number
  video_seconds?: number
  cycles: Cycle[]
  median_cycle_s: number
  observed_min: number
  rating: number
  allowance: number
  smv: number
  flags: string[]
  check_by_hand: boolean
  confidence: number
  model?: string | null
  notes?: string
}

export type TimeStudyInput = {
  video: File
  styleId: string
  operationId: string
  lineId: string
  fps: number
  rating: number
  allowance: number
}

/** Unusual = more than this far from the median cycle. Keep in step with the backend default (#2). */
export const FLAG_THRESHOLD = 0.25

export function median(xs: number[]): number {
  if (xs.length === 0) return 0
  const s = [...xs].sort((a, b) => a - b)
  const m = Math.floor(s.length / 2)
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}

const round = (n: number, d: number) => Math.round(n * 10 ** d) / 10 ** d

/** SMV = mean(kept cycles) × rating × (1 + allowance), in minutes, 2 decimals like the backend (#2). */
export function recompute(study: TimeStudy, changes: { excluded?: number[]; rating?: number; allowance?: number }): TimeStudy {
  const excluded = new Set(changes.excluded ?? study.cycles.filter((c) => c.excluded).map((c) => c.index))
  const rating = changes.rating ?? study.rating
  const allowance = changes.allowance ?? study.allowance
  const med = median(study.cycles.map((c) => c.duration_s))
  const cycles = study.cycles.map((c) => {
    const off = med ? (c.duration_s - med) / med : 0
    const flag: Cycle['flag'] = Math.abs(off) > FLAG_THRESHOLD ? (off > 0 ? 'slow' : 'fast') : null
    return { ...c, excluded: excluded.has(c.index), flag }
  })
  const kept = cycles.filter((c) => !c.excluded).map((c) => c.duration_s)
  const observedMin = kept.length ? kept.reduce((a, b) => a + b, 0) / kept.length / 60 : 0
  return {
    ...study,
    cycles,
    rating,
    allowance,
    median_cycle_s: med,
    observed_min: round(observedMin, 4),
    smv: round(observedMin * rating * (1 + allowance), 2),
  }
}

const sampleStudy = sample as TimeStudy

export function runTimeStudy(input: TimeStudyInput): Promise<Result<TimeStudy>> {
  const form = new FormData()
  form.append('video', input.video)
  form.append('style_id', input.styleId)
  form.append('operation_id', input.operationId)
  form.append('line_id', input.lineId)
  form.append('fps', String(input.fps))
  form.append('rating', String(input.rating))
  form.append('allowance', String(input.allowance))
  return apiOrMock<TimeStudy>('/time-study', { method: 'POST', body: form }, () =>
    recompute({ ...sampleStudy, fps: input.fps }, { rating: input.rating, allowance: input.allowance }),
  )
}

export function updateTimeStudy(
  study: TimeStudy,
  changes: { excluded: number[]; rating: number; allowance: number },
): Promise<Result<TimeStudy>> {
  const body = { excluded_cycles: changes.excluded, rating: changes.rating, allowance: changes.allowance }
  return apiOrMock<TimeStudy>(`/time-study/${study.id}`, { method: 'PATCH', body: JSON.stringify(body) }, () =>
    recompute(study, changes),
  )
}

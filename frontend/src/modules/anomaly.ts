/**
 * The anomaly model in the browser, so an inspection tablet keeps screening pieces when the
 * factory WiFi drops. Same maths as backend/app/quality/anomaly.py: keep features() identical
 * (anomaly.test.ts checks it against numbers from the Python code).
 */
import { apiFetch, json } from '../api/client'

export type AnomalyModel = {
  version: number
  style_id: string
  view: string
  size: number
  patch: number
  stride: number
  position_weight: number
  mean: number[]
  std: number[]
  bank: number[]
  bank_rows: number
  dims: number
  threshold: number
  trained_on: number
  trained_at?: string
}

export type AnomalySummary = Omit<AnomalyModel, 'bank' | 'mean' | 'std'> & { id: string; held_out_scores?: number[] }

export type AnomalyResult = {
  score: number
  threshold: number
  flagged: boolean
  ratio: number
  heatmap: number[]
  grid: number
  box: number[] | null
}

const DIMS = 10

/** Prepared image: size x size RGB floats 0-255, row by row. */
export function features(rgb: Float64Array, size: number, patch: number, stride: number): Float64Array {
  const grid = Math.floor((size - patch) / stride) + 1
  const gray = new Float64Array(size * size)
  for (let i = 0; i < size * size; i++) gray[i] = 0.299 * rgb[i * 3] + 0.587 * rgb[i * 3 + 1] + 0.114 * rgb[i * 3 + 2]
  const dx = new Float64Array(size * size)
  const dy = new Float64Array(size * size)
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const i = y * size + x
      if (x > 0) dx[i] = Math.abs(gray[i] - gray[i - 1])
      if (y > 0) dy[i] = Math.abs(gray[i] - gray[i - size])
    }
  const out = new Float64Array(grid * grid * DIMS)
  const n = patch * patch
  let k = 0
  for (let gi = 0; gi < grid; gi++)
    for (let gj = 0; gj < grid; gj++) {
      const y0 = gi * stride
      const x0 = gj * stride
      const sum = [0, 0, 0]
      const sq = [0, 0, 0]
      let ex = 0
      let ey = 0
      for (let y = y0; y < y0 + patch; y++)
        for (let x = x0; x < x0 + patch; x++) {
          const i = y * size + x
          for (let c = 0; c < 3; c++) {
            const v = rgb[i * 3 + c]
            sum[c] += v
            sq[c] += v * v
          }
          ex += dx[i]
          ey += dy[i]
        }
      const o = k * DIMS
      for (let c = 0; c < 3; c++) {
        const mean = sum[c] / n
        out[o + c] = mean / 255
        out[o + 3 + c] = Math.sqrt(Math.max(sq[c] / n - mean * mean, 0)) / 255 // population std, like numpy
      }
      out[o + 6] = ex / n / 255
      out[o + 7] = ey / n / 255
      out[o + 8] = gi / (grid - 1)
      out[o + 9] = gj / (grid - 1)
      k++
    }
  return out
}

/** Distance from each patch to its nearest normal patch. */
export function patchScores(model: AnomalyModel, feats: Float64Array): Float64Array {
  const rows = feats.length / DIMS
  const out = new Float64Array(rows)
  const z = new Float64Array(DIMS)
  for (let r = 0; r < rows; r++) {
    for (let d = 0; d < DIMS; d++) {
      const f = feats[r * DIMS + d]
      z[d] = d >= 8 ? f * model.position_weight * 4 : (f - model.mean[d]) / model.std[d]
    }
    let best = Infinity
    for (let b = 0; b < model.bank_rows; b++) {
      let s = 0
      for (let d = 0; d < DIMS; d++) {
        const t = z[d] - model.bank[b * DIMS + d]
        s += t * t
        if (s >= best) break
      }
      if (s < best) best = s
    }
    out[r] = Math.sqrt(best)
  }
  return out
}

export function scoreFeatures(model: AnomalyModel, feats: Float64Array): AnomalyResult {
  const s = patchScores(model, feats)
  const grid = Math.round(Math.sqrt(s.length))
  const heatmap = Array.from(s, (v) => Math.round((v / model.threshold) * 1000) / 1000)
  const worst = Math.max(...s)
  const flagged = worst > model.threshold
  let box: number[] | null = null
  if (flagged) {
    let r0 = grid, c0 = grid, r1 = -1, c1 = -1
    heatmap.forEach((v, i) => {
      if (v <= 1) return
      const r = Math.floor(i / grid), c = i % grid
      r0 = Math.min(r0, r); c0 = Math.min(c0, c); r1 = Math.max(r1, r); c1 = Math.max(c1, c)
    })
    const k = (v: number) => Math.round((v / model.size) * 10000) / 10
    box = [k(r0 * model.stride), k(c0 * model.stride), k(r1 * model.stride + model.patch), k(c1 * model.stride + model.patch)]
  }
  return { score: worst, threshold: model.threshold, flagged, ratio: worst / model.threshold, heatmap, grid, box }
}

/** Photo -> size x size RGB (a canvas resize stands in for OpenCV's INTER_AREA: close, not identical). */
export async function prepare(file: Blob, size: number): Promise<Float64Array> {
  const bitmap = await createImageBitmap(file)
  const canvas = document.createElement('canvas')
  canvas.width = size
  canvas.height = size
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  if (!ctx) throw new Error('This browser cannot read the photo')
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(bitmap, 0, 0, size, size)
  const px = ctx.getImageData(0, 0, size, size).data
  const rgb = new Float64Array(size * size * 3)
  for (let i = 0; i < size * size; i++) {
    rgb[i * 3] = px[i * 4]
    rgb[i * 3 + 1] = px[i * 4 + 1]
    rgb[i * 3 + 2] = px[i * 4 + 2]
  }
  return rgb
}

export async function checkOffline(model: AnomalyModel, photo: Blob): Promise<AnomalyResult> {
  const rgb = await prepare(photo, model.size)
  return scoreFeatures(model, features(rgb, model.size, model.patch, model.stride))
}

// --- keeping the model and the results on the tablet ------------------------------------------------

const MODEL_KEY = (styleId: string) => `linesight.anomaly.${styleId}`
const QUEUE_KEY = 'linesight.offline-results'

export type OfflineResult = {
  style_id: string
  line_id: string
  checked_at: string
  flagged: boolean
  score: number
  threshold: number
  box: number[] | null
}

export async function downloadModel(styleId: string): Promise<AnomalyModel> {
  const model = await apiFetch<AnomalyModel>(`/quality/models/${encodeURIComponent(styleId)}`)
  localStorage.setItem(MODEL_KEY(styleId), JSON.stringify(model))
  return model
}

export function savedModel(styleId: string): AnomalyModel | null {
  const raw = localStorage.getItem(MODEL_KEY(styleId))
  return raw ? (JSON.parse(raw) as AnomalyModel) : null
}

export function queued(): OfflineResult[] {
  return JSON.parse(localStorage.getItem(QUEUE_KEY) ?? '[]') as OfflineResult[]
}

export function queue(r: OfflineResult): void {
  localStorage.setItem(QUEUE_KEY, JSON.stringify([...queued(), r]))
}

/** Send what the tablet checked while offline. Returns how many were sent. */
export async function flushQueue(): Promise<number> {
  const items = queued()
  if (!items.length) return 0
  await apiFetch('/quality/offline', json(items))
  localStorage.setItem(QUEUE_KEY, '[]')
  return items.length
}

export function listModels(): Promise<AnomalySummary[]> {
  return apiFetch<AnomalySummary[]>('/quality/models')
}

export function trainModel(styleId: string, photos: File[]): Promise<AnomalySummary> {
  const form = new FormData()
  form.append('style_id', styleId)
  photos.forEach((p) => form.append('photos', p))
  return apiFetch<AnomalySummary>('/quality/models', { method: 'POST', body: form })
}

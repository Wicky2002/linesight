/**
 * Final measurement (issues #7–#9): POST /measurement/check, GET /batches, POST /batches/{id}/decision.
 * Batches follow docs/data-model.md. Points are [y, x] on 0–1000 over the corrected mat image.
 */
import { apiFetch, apiOrMock, json, type Result } from '../api/client'
import sampleCheck from '@examples/measurement-check.json'
import sampleBatches from '@examples/batches.json'

export type Verdict = 'pass' | 'fail' | 'check_by_hand'

export const POINT_LABELS: Record<string, string> = {
  chest_width: 'Chest width',
  body_length: 'Body length',
  sleeve_length: 'Sleeve length',
  hem_width: 'Hem width',
}

export type Measurement = {
  point: string
  value_cm: number | null
  spec_cm: number
  tolerance_cm: number
  diff_cm: number | null
  result: Verdict
  confidence: number
  /** two [y, x] points on the corrected mat image, 0–1000 (empty when the point was not found) */
  points: number[][]
  /** expanded uncertainty (k=2, about 95%) in cm */
  uncertainty_cm?: number | null
  /** did each end snap to the garment's edge */
  snapped?: boolean[]
  /** length before snapping, as Gemini placed the points */
  gemini_cm?: number | null
  /** value ± uncertainty crosses a tolerance limit: measure by hand */
  too_close?: boolean
}

export type MeasurementCheck = {
  id: string
  batch_id: string
  style_id: string
  line_id: string
  size: string
  result: Verdict
  measurements: Measurement[]
  markers_found: number
  scale_px_per_cm: number | null
  check_by_hand: boolean
  reasons: string[]
  /** data URL or storage URL of the rectified photo with points drawn, when the backend sends one */
  annotated_image: string | null
  notes?: string
  created_at: string
  /** the batch after this garment was added */
  batch?: Batch
  /** AQL class of this garment */
  severity?: 'none' | 'minor' | 'major' | 'pending'
}

export type AqlSide = { aql: string; accept: number; reject: number; found: number; letter: string }
export type AqlStatus = {
  lot_size: number
  sample_size: number
  inspected: number
  major: AqlSide
  minor: AqlSide
  verdict: 'continue' | 'accept' | 'reject'
  more_to_check: number
  message: string
}
export type AqlPlan = { lot_size: number; code_letter: string; sample_size: number; major: AqlSide; minor: AqlSide }

export function getAqlPlan(lotSize: number): Promise<AqlPlan> {
  return apiFetch<AqlPlan>(`/aql/plan?lot_size=${lotSize}`)
}

/** A `batches` document. */
export type Batch = {
  id: string
  style_id: string
  line_id: string
  size: string
  date: string
  pieces_measured: number
  pieces_passed: number
  pass_rate: number
  failed_points: { point: string; spec_cm: number; tolerance_cm: number; worst_cm: number }[]
  /** 'measuring' until sample_size garments are in */
  status: Verdict | 'measuring'
  ship_decision: 'ship' | 'hold' | 'pending'
  measured_at: string | null
  pieces_check_by_hand?: number
  sample_size?: number
  /** set when the batch is judged by AQL (ISO 2859-1) */
  aql?: AqlStatus
  majors?: number
  minors?: number
}

export function checkGarment(input: {
  photo: File
  styleId: string
  lineId: string
  size: string
  batchId: string
  lotSize?: number | null
  visualDefect?: 'none' | 'minor' | 'major'
}): Promise<Result<MeasurementCheck>> {
  const form = new FormData()
  form.append('photo', input.photo)
  form.append('style_id', input.styleId)
  form.append('line_id', input.lineId)
  form.append('size', input.size)
  form.append('batch_id', input.batchId)
  if (input.lotSize) form.append('lot_size', String(input.lotSize))
  if (input.visualDefect && input.visualDefect !== 'none') form.append('visual_defect', input.visualDefect)
  return apiOrMock<MeasurementCheck>('/measurement/check', { method: 'POST', body: form }, () => ({
    ...(sampleCheck as MeasurementCheck),
    batch_id: input.batchId,
    created_at: new Date().toISOString(),
  }))
}

export function listBatches(): Promise<Result<Batch[]>> {
  return apiOrMock<Batch[]>('/batches', {}, () => sampleBatches as Batch[])
}

export function decideBatch(batch: Batch, decision: 'ship' | 'hold'): Promise<Result<Batch>> {
  return apiOrMock<Batch>(`/batches/${batch.id}/decision`, json({ ship_decision: decision }), () => ({
    ...batch,
    ship_decision: decision,
  }))
}

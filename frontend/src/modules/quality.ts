/** Inline quality check (issue #6, backend/app/routers/quality.py). */
import { apiFetch, apiOrMock, json, type Result } from '../api/client'
import { getLang, tr } from '../i18n'
import sampleCheck from '@examples/quality-check.json'
import sampleList from '@examples/quality-inspections.json'

export type DefectType = 'skipped_stitches' | 'wrinkled_seam' | 'crooked_pocket' | 'loose_threads' | 'stain' | 'other'

export const DEFECT_LABELS: Record<DefectType, string> = {
  skipped_stitches: 'Skipped stitches',
  wrinkled_seam: 'Wrinkled seam',
  crooked_pocket: 'Crooked pocket / placket',
  loose_threads: 'Loose threads',
  stain: 'Stain',
  other: 'Other',
}

export type Defect = {
  type: DefectType
  description: string
  /** [ymin, xmin, ymax, xmax] on the piece photo, 0–1000 */
  box_2d: number[]
  severity: 'minor' | 'major' | 'critical'
  likely_operation_id: string | null
  confidence: number
}

/** An `inspections` document. */
export type Inspection = {
  id: string
  style_id: string
  line_id: string
  date: string
  result: 'pass' | 'fail' | 'check_by_hand'
  defects: Defect[]
  likely_operation_id: string | null
  confidence: number
  check_by_hand: boolean
  reasons: string[]
  notes?: string
  image_quality?: { ok?: boolean; sharpness?: number; brightness?: number }
  inspector_id?: string
  source?: string
  created_at: string
  /** The anomaly model's view, when the style has one (backend/app/quality/anomaly.py). */
  anomaly?: { score: number; threshold: number; flagged: boolean; ratio?: number; heatmap?: number[]; grid?: number; box: number[] | null }
  screened_by?: 'gemini' | 'anomaly' | 'anomaly+gemini'
  gemini?: { result: string; defects: string[] }
  review?: { true_result: 'pass' | 'fail'; true_defects: string[]; agreed: boolean; note?: string; by: string; at: string }
}

export type SourceScore = { precision: number | null; recall: number | null; f1: number | null; tp: number; fp: number; fn: number }

/** GET /quality/scores: Gemini and the anomaly model measured on the inspectors' labels. */
export type QualityScores = {
  style_id: string | null
  labelled: number
  gemini: SourceScore
  anomaly: SourceScore
  by_defect: Record<string, { gemini: { recall: number | null; pieces: number }; anomaly: { recall: number | null; pieces: number }; use: 'gemini' | 'anomaly' }>
  skip_gemini_when_normal: boolean
  anomaly_flags_are_notes: boolean
  rule: string
}

export function reviewInspection(
  id: string,
  body: { agree: boolean; true_result?: 'pass' | 'fail'; true_defects?: string[]; note?: string },
): Promise<Inspection> {
  return apiFetch<Inspection>(`/quality/inspections/${encodeURIComponent(id)}/review`, json(body)).then(normalizeInspection)
}

/** Defect type for running text: "skipped stitches" in English, the translated label otherwise. */
export function defectName(type: string): string {
  return getLang() === 'en' ? type.replace(/_/g, ' ') : tr(DEFECT_LABELS[type as DefectType] ?? type)
}

export function getScores(styleId: string): Promise<QualityScores> {
  return apiFetch<QualityScores>(`/quality/scores?style_id=${encodeURIComponent(styleId)}`)
}

/** Seed and older documents may lack optional fields; make them safe to render. */
export function normalizeInspection(i: Partial<Inspection> & { id: string }): Inspection {
  return {
    style_id: '',
    line_id: '',
    date: '',
    result: 'check_by_hand',
    likely_operation_id: null,
    confidence: 0,
    check_by_hand: false,
    created_at: '',
    ...i,
    defects: (i.defects ?? []).map((d) => ({ ...d, box_2d: d.box_2d ?? [], description: d.description ?? '' })),
    reasons: i.reasons ?? [],
    notes: i.notes ?? '',
  }
}

export function checkPiece(input: { piece: File; golden: File; styleId: string; lineId: string }): Promise<Result<Inspection>> {
  const form = new FormData()
  form.append('piece', input.piece)
  form.append('golden', input.golden)
  form.append('style_id', input.styleId)
  form.append('line_id', input.lineId)
  return apiOrMock<Inspection>('/quality/check', { method: 'POST', body: form }, () => ({
    ...(sampleCheck as Inspection),
    line_id: input.lineId,
    created_at: new Date().toISOString(),
  })).then((r) => ({ ...r, data: normalizeInspection(r.data) }))
}

export function listInspections(lineId?: string): Promise<Result<Inspection[]>> {
  const q = new URLSearchParams({ limit: '20' })
  if (lineId) q.set('line_id', lineId)
  return apiOrMock<Inspection[]>(`/quality/inspections?${q}`, {}, () =>
    (sampleList as Inspection[]).filter((i) => !lineId || i.line_id === lineId),
  ).then((r) => ({ ...r, data: r.data.map(normalizeInspection) }))
}

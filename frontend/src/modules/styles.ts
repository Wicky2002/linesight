/** Styles and their operations (seed: ST-1042). Shared by time study, line planning and quality. */
import { apiOrMock, type Result } from '../api/client'
import sampleOps from '@examples/style-operations.json'

/** An `operations` document (docs/data-model.md). */
export type Operation = { id: string; style_id: string; sequence: number; name: string; machine: string; smv: number }

export function getStyleOperations(styleId: string): Promise<Result<Operation[]>> {
  return apiOrMock<Operation[]>(`/styles/${encodeURIComponent(styleId)}/operations`, {}, () =>
    (sampleOps as Operation[]).map((o) => ({ ...o, style_id: styleId })),
  )
}

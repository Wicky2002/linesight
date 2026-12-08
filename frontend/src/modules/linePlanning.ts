/** Line planning API (issues #3, #4). Names follow docs/data-model.md (operations, line_plans). */
import { apiOrMock, json, type Result } from '../api/client'
import samplePlan from '@examples/line-plan.json'
import sampleOps from '@examples/style-operations.json'

/** An `operations` document. */
export type Operation = { id: string; style_id: string; sequence: number; name: string; machine: string; smv: number }

export type Assignment = { station: number; operation_ids: string[]; workers: number; load_min: number }
export type PlanSide = {
  assignments: Assignment[]
  bottleneck_station: number
  bottleneck_operation_id: string
  cycle_time_min: number
  efficiency: number
  pieces_per_hour: number
}
export type LinePlan = {
  id: string
  style_id: string
  line_id: string
  workers: number
  total_smv: number
  target_per_hour?: number
  before: PlanSide
  after: PlanSide
  explanation: string
  status: 'draft' | 'approved' | 'rejected'
  solver?: string
  model?: string
}

export function getStyleOperations(styleId: string): Promise<Result<Operation[]>> {
  return apiOrMock<Operation[]>(`/styles/${encodeURIComponent(styleId)}/operations`, {}, () =>
    (sampleOps as Operation[]).map((o) => ({ ...o, style_id: styleId })),
  )
}

export function planLine(input: { styleId: string; lineId: string; workers: number; operations: Operation[] }): Promise<Result<LinePlan>> {
  return apiOrMock<LinePlan>(
    '/line-plan',
    json({
      style_id: input.styleId,
      line_id: input.lineId,
      workers: input.workers,
      operations: input.operations.map((o) => ({ id: o.id, smv: o.smv })),
    }),
    () => samplePlan as LinePlan,
  )
}

export function decidePlan(plan: LinePlan, decision: 'approve' | 'reject'): Promise<Result<LinePlan>> {
  return apiOrMock<LinePlan>(`/line-plan/${plan.id}/decision`, json({ decision }), () => ({
    ...plan,
    status: decision === 'approve' ? 'approved' : 'rejected',
  }))
}

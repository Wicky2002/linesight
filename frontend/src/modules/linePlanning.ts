/** Line planning API (issues #3, #4). */
import { apiOrMock, json, type Result } from '../api/client'
import samplePlan from '@examples/line-plan.json'
import sampleOps from '@examples/style-operations.json'

export type Operation = { id: string; name: string; smv_min: number }
export type StyleOperations = { style_id: string; style_name: string; operations: Operation[] }

export type Station = { worker: string; operations: string[]; load_min: number }
export type PlanSide = {
  stations: Station[]
  bottleneck: { worker: string; operation_id: string; operation: string; load_min: number }
  cycle_time_min: number
  efficiency: number
  output_per_hour: number
}
export type LinePlan = {
  plan_id: string
  style_id: string
  workers: number
  total_smv_min: number
  before: PlanSide
  after: PlanSide
  explanation: string
  status: 'proposed' | 'approved' | 'rejected'
  solver?: string
  model?: string
}

export function getStyleOperations(styleId: string): Promise<Result<StyleOperations>> {
  return apiOrMock<StyleOperations>(`/styles/${encodeURIComponent(styleId)}/operations`, {}, () => sampleOps as StyleOperations)
}

export function planLine(input: { styleId: string; workers: number; operations: Operation[] }): Promise<Result<LinePlan>> {
  return apiOrMock<LinePlan>(
    '/line-plan',
    json({ style_id: input.styleId, workers: input.workers, operations: input.operations }),
    () => samplePlan as LinePlan,
  )
}

export function decidePlan(plan: LinePlan, decision: 'approve' | 'reject'): Promise<Result<LinePlan>> {
  return apiOrMock<LinePlan>(`/line-plan/${plan.plan_id}/decision`, json({ decision }), () => ({
    ...plan,
    status: decision === 'approve' ? 'approved' : 'rejected',
  }))
}

/**
 * Workflows, approvals and audit (issues #13, #14, #17; backend/app/routers/workflows.py,
 * approvals.py, audit.py). Sample responses were captured from that backend.
 */
import { ApiError, apiFetch, apiOrMock, json, type Result } from '../api/client'
import { tr, type Lang } from '../i18n'
import sampleDraft from '@examples/workflow-draft.json'
import sampleList from '@examples/workflows.json'
import sampleTest from '@examples/workflow-test.json'
import sampleRun from '@examples/workflow-run.json'
import sampleRuns from '@examples/workflow-runs.json'
import sampleApprovals from '@examples/approvals.json'
import sampleAudit from '@examples/audit.json'

export type Trigger = { type: 'schedule' | 'event'; time?: string | null; days?: string[]; event?: string | null }
export type Condition = { metric: string; op: string; value?: number | null; status?: string | null; line_id?: string | null; hours?: number | null }
export type Action = { tool: string; to_role?: string | null; channel?: string | null; message?: string | null; days?: number | null }
export type WorkflowSpec = {
  name: string
  description: string
  trigger: Trigger
  reads?: string[]
  conditions: Condition[]
  match?: 'all' | 'any'
  actions: Action[]
  needs_approval: boolean
}

/** A `workflows` document. */
export type Workflow = {
  id: string
  request: string
  workflow: WorkflowSpec
  summary: string
  warnings: string[]
  status: 'draft' | 'active' | 'paused'
  created_by?: string
  created_at: string
  updated_at?: string
}

export type FiredAction = { tool: string; to?: string; channel?: string | null; preview?: string; needs_approval?: boolean }
export type Fired = { at: string; line_id: string | null; reason: string; trigger_id?: string | null; actions?: FiredAction[] }
export type LineReport = {
  inspections?: number
  failed?: number
  defect_rate?: number
  batches?: number
  batches_failed?: string[]
  batch_pass_rate?: number | null
  top_defect?: string | null
}
export type DryRun = {
  workflow_id: string
  run_id: string
  summary_of_workflow: string
  date: string
  events_checked: number
  fired: Fired[]
  summary: string
  report: Record<string, LineReport>
}

export type ToolCall = { tool: string; args: Record<string, unknown>; status: string }
/** A `workflow_runs` document. */
export type WorkflowRun = {
  id: string | null
  workflow_id: string
  mode: 'dry_run' | 'live'
  engine?: string
  date: string
  status: string
  fired_count: number
  fired?: Fired[]
  tool_calls?: ToolCall[]
  messages_sent?: number
  approval_ids?: string[]
  stopped_reason?: string | null
  engine_error?: string | null
  summary?: string
  created_at: string
}

/** An `approvals` document. */
export type Approval = {
  id: string
  kind: 'hold_batch' | 'send_email' | 'move_workers' | string
  target: string
  summary: string
  details?: Record<string, unknown>
  requested_by: string
  workflow_id?: string | null
  workflow_run_id?: string | null
  status: 'pending' | 'approved' | 'rejected'
  decided_by?: string | null
  decided_at?: string | null
  note?: string
  outcome?: Record<string, unknown>
  created_at: string
}

/** An `audit_log` document. */
export type AuditEntry = {
  id: string
  actor: string
  actor_name?: string
  action: string
  target: string
  details?: Record<string, unknown>
  model?: string | null
  confidence?: number | null
  by?: string | null
  date?: string
  created_at: string
}

const ACTOR_KINDS: Record<string, string> = { ai: 'AI', agent: 'Agent', system: 'System', safety: 'Safety check', approval: 'Approval' }

/** "ai:time_study" -> "AI · time study"; a person's display name when the API sent one. */
export function actorLabel(a: Pick<AuditEntry, 'actor' | 'actor_name'>): string {
  if (a.actor_name) return a.actor_name
  const [kind, rest] = a.actor.split(':', 2)
  if (kind === 'user') return tr('A user')
  const k = tr(ACTOR_KINDS[kind] ?? kind)
  return rest ? `${k} · ${tr(rest.replace(/_/g, ' '))}` : k
}

/** "quality.offline_upload" -> "Quality: offline upload". */
export function actionLabel(action: string): string {
  const [area, ...rest] = action.split('.')
  const what = rest.join(' ').replace(/_/g, ' ')
  const a = area.replace(/_/g, ' ')
  return `${a.charAt(0).toUpperCase()}${a.slice(1)}${what ? `: ${what}` : ''}`
}

export const EXAMPLE_REQUESTS = [
  'If defects go above 3%, alert the supervisor',
  "Every morning at 8, send me a report of yesterday's lines",
  'If a batch fails final check, hold it and email the buyer',
  'When a piece fails inline inspection, find out why and tell the supervisor',
  'If a line stays under 80% of target for 2 hours, draft a new line plan for me to approve',
  'Every morning at 7:30, warn the merchandiser about orders that will miss their date',
  'When a line starts a new style, schedule a time study of each step within 2 days',
]

/** When the builder refuses part of a request (HTTP 422). */
export class WorkflowRejected extends Error {
  readonly unsupported: string[]
  constructor(message: string, unsupported: string[]) {
    super(message)
    this.unsupported = unsupported
  }
}

const now = () => new Date().toISOString()

export async function draftWorkflow(request: string, language: Lang = 'en'): Promise<Result<Workflow>> {
  try {
    return await apiOrMock<Workflow>('/workflows/draft', json({ request, language }), () => ({ ...(sampleDraft as Workflow), request, created_at: now() }))
  } catch (err) {
    if (err instanceof ApiError && err.status === 422) {
      const d = err.detail as { unsupported?: string[] } | null
      throw new WorkflowRejected(err.message, d?.unsupported ?? [])
    }
    throw err
  }
}

export function listWorkflows(): Promise<Result<Workflow[]>> {
  return apiOrMock<Workflow[]>('/workflows', {}, () => sampleList as Workflow[])
}

export function testWorkflow(id: string, date?: string): Promise<Result<DryRun>> {
  return apiOrMock<DryRun>(`/workflows/${id}/test`, json(date ? { date } : {}), () => ({ ...(sampleTest as DryRun), workflow_id: id }))
}

export type ReplayDay = { date: string; fired: number; had_data: boolean; items: { at: string | null; line_id: string | null; reason: string }[] }
export type Replay = { from: string; to: string; days: number; fired_total: number; days_fired: number; days_with_data: number; by_day: ReplayDay[]; summary: string }

/** Dry run on each of the last `days` days. Real API only: a sample history would mislead. */
export function replayWorkflow(id: string, days = 30): Promise<Replay> {
  return apiFetch<Replay>(`/workflows/${id}/replay`, json({ days }))
}

export function setWorkflowStatus(wf: Workflow, status: 'active' | 'paused'): Promise<Result<Workflow>> {
  const path = status === 'active' ? 'activate' : 'pause'
  return apiOrMock<Workflow>(`/workflows/${wf.id}/${path}`, { method: 'POST' }, () => ({ ...wf, status, updated_at: now() }))
}

export function runWorkflow(id: string): Promise<Result<WorkflowRun>> {
  return apiOrMock<WorkflowRun>(`/workflows/${id}/run`, json({}), () => ({ ...(sampleRun as WorkflowRun), workflow_id: id, created_at: now() }))
}

export function listRuns(id: string): Promise<Result<WorkflowRun[]>> {
  return apiOrMock<WorkflowRun[]>(`/workflows/${id}/runs`, {}, () => (sampleRuns as WorkflowRun[]).map((r) => ({ ...r, workflow_id: id })))
}

export function listApprovals(status: 'pending' | 'all'): Promise<Result<Approval[]>> {
  const q = status === 'pending' ? 'pending' : ''
  return apiOrMock<Approval[]>(`/approvals?status=${q}`, {}, () => (sampleApprovals as Approval[]).filter((a) => status === 'all' || a.status === 'pending'))
}

export function decideApproval(ap: Approval, decision: 'approve' | 'reject', note: string): Promise<Result<Approval>> {
  return apiOrMock<Approval>(`/approvals/${ap.id}/decide`, json({ decision, note }), () => ({
    ...ap,
    status: decision === 'approve' ? 'approved' : 'rejected',
    decided_by: 'u-manager',
    decided_at: now(),
    note,
    outcome: decision === 'approve' && ap.kind === 'hold_batch' ? { batch: ap.target, ship_decision: 'hold' } : {},
  }))
}

export function listAudit(limit = 30): Promise<Result<AuditEntry[]>> {
  return apiOrMock<AuditEntry[]>(`/audit?limit=${limit}`, {}, () => (sampleAudit as AuditEntry[]).slice(0, limit))
}

export const TOOL_LABELS: Record<string, string> = {
  send_report: 'Send a report',
  send_alert: 'Send an alert',
  create_ticket: 'Open a maintenance ticket',
  send_email: 'Email (needs approval)',
  hold_batch: 'Hold the batch (needs approval)',
  request_approval: 'Ask for approval',
  find_cause: 'Find the cause',
  rebalance_line: 'Draft a new line plan (needs approval)',
  check_shipments: 'Check order ship dates',
  schedule_time_studies: 'Schedule time studies',
}

export const KIND_LABELS: Record<string, string> = { hold_batch: 'Hold batch', send_email: 'Send email', move_workers: 'Move workers', line_plan: 'New line plan' }

/** "When: …\nIf: …" → [{label: 'When', text: '…'}] */
export function summaryLines(summary: string): { label: string; text: string }[] {
  return summary
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const m = /^([A-Za-z ]{2,12}):\s*(.*)$/.exec(line)
      return m ? { label: m[1], text: m[2] } : { label: '', text: line }
    })
}

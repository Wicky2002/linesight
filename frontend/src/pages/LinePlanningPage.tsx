import { useTr } from '../i18n'
import { useEffect, useState } from 'react'
import { errorMessage, type Source } from '../api/client'
import { Card, ErrorNote, HBars, PageHeader, Pill, SourceBadge, Spinner, Stat } from '../components/ui'
import { pct } from '../components/helpers'
import { decidePlan, getStyleOperations, planLine, type LinePlan, type Operation, type PlanSide } from '../modules/linePlanning'
import { LineSelect, StyleSelect } from '../components/pickers'

export function LinePlanningPage() {
  const tr = useTr()
  const [styleId, setStyleId] = useState('ST-1042')
  const [lineId, setLineId] = useState('L1')
  const [ops, setOps] = useState<Operation[]>([])
  const [workers, setWorkers] = useState(6)
  const [plan, setPlan] = useState<LinePlan | null>(null)
  const [source, setSource] = useState<Source | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    getStyleOperations(styleId)
      .then((r) => live && setOps([...r.data].sort((a, b) => a.sequence - b.sequence)))
      .catch((e: unknown) => live && setError(errorMessage(e)))
    return () => {
      live = false
    }
  }, [styleId])

  const total = ops.reduce((s, o) => s + o.smv, 0)
  const names = Object.fromEntries(ops.map((o) => [o.id, o.name]))

  async function run() {
    setBusy(true)
    setError(null)
    try {
      const r = await planLine({ styleId, lineId, workers, operations: ops })
      setPlan(r.data)
      setSource(r.source)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function decide(decision: 'approve' | 'reject') {
    if (!plan) return
    try {
      setPlan((await decidePlan(plan, decision)).data)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <>
      <PageHeader title={tr('Line planning')} subtitle={tr('Share operations between workers so no one becomes the bottleneck.')} />

      <Card title={tr('Operations')}>
        <div className="form-row" style={{ marginBottom: '0.75rem' }}>
          <label>
            <span className="field-label">{tr('Style')}</span>
            <StyleSelect value={styleId} onChange={setStyleId} />
          </label>
          <label>
            <span className="field-label">{tr('Line')}</span>
            <LineSelect value={lineId} onChange={setLineId} />
          </label>
          <label>
            <span className="field-label">{tr('Workers')}</span>
            <input type="number" min={1} max={60} value={workers} onChange={(e) => setWorkers(Number(e.target.value))} />
          </label>
          <div className="stat">
            <div className="stat-label">{tr('Total SMV')}</div>
            <div className="stat-value">{total.toFixed(2)}</div>
            <div className="stat-hint">{tr('ideal {x} min / worker', { x: (total / Math.max(workers, 1)).toFixed(2) })}</div>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>{tr('Operation')}</th>
                <th>{tr('Machine')}</th>
                <th className="num">{tr('SMV (min)')}</th>
              </tr>
            </thead>
            <tbody>
              {ops.map((o, i) => (
                <tr key={o.id}>
                  <td>{o.sequence}</td>
                  <td>{o.name}</td>
                  <td className="muted">{o.machine}</td>
                  <td className="num">
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      aria-label={tr('SMV for {name}', { name: o.name })}
                      style={{ width: 90, textAlign: 'right' }}
                      value={o.smv}
                      onChange={(e) => setOps(ops.map((x, j) => (j === i ? { ...x, smv: Number(e.target.value) } : x)))}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="row" style={{ marginTop: '0.75rem' }}>
          <button className="btn btn-primary" onClick={() => void run()} disabled={busy || ops.length === 0}>
            {busy ? tr('Planning…') : tr('Balance the line')}
          </button>
          {busy && <Spinner label={tr('OR-Tools is sharing the work')} />}
        </div>
        <ErrorNote error={error} />
      </Card>

      {plan && (
        <>
          <div className="stats">
            <Stat label={tr('Line efficiency')} value={pct(plan.after.efficiency)} tone="pass" hint={tr('was {x}', { x: pct(plan.before.efficiency) })} />
            <Stat
              label={tr('Polos per hour')}
              value={plan.after.pieces_per_hour.toFixed(1)}
              tone="pass"
              hint={tr('was {x} (+{x2})', { x: plan.before.pieces_per_hour.toFixed(1), x2: pct(plan.after.pieces_per_hour / plan.before.pieces_per_hour - 1, 0) })}
            />
            <Stat
              label={tr('Slowest station now')}
              value={`${plan.after.cycle_time_min.toFixed(2)} min`}
              hint={names[plan.after.bottleneck_operation_id] ?? plan.after.bottleneck_operation_id}
            />
            <Stat label={tr('Bottleneck before')} value={`${plan.before.cycle_time_min.toFixed(2)} min`} hint={tr('Station {bottleneck_station}', { bottleneck_station: plan.before.bottleneck_station })} tone="fail" />
          </div>

          <Card
            title={tr('What changes')}
            aside={
              <div className="row">
                <SourceBadge source={source} />
                <PlanStatus status={plan.status} />
              </div>
            }
          >
            <p className="explain" style={{ marginTop: 0 }}>
              {plan.explanation}
            </p>
            {plan.status === 'draft' && (
              <div className="row" style={{ marginTop: '0.75rem' }}>
                <button className="btn btn-success" onClick={() => void decide('approve')}>{tr('Approve plan')}</button>
                <button className="btn btn-danger" onClick={() => void decide('reject')}>{tr('Reject')}</button>
              </div>
            )}
          </Card>

          <div className="grid grid-2">
            {/* one scale for both, so the shorter bottleneck is visible */}
            <PlanCard
              title={tr('Before')}
              side={plan.before}
              names={names}
              ideal={plan.total_smv / plan.workers}
              max={Math.max(plan.before.cycle_time_min, plan.after.cycle_time_min) * 1.1}
            />
            <PlanCard
              title={tr('After')}
              side={plan.after}
              names={names}
              ideal={plan.total_smv / plan.workers}
              max={Math.max(plan.before.cycle_time_min, plan.after.cycle_time_min) * 1.1}
            />
          </div>
        </>
      )}
    </>
  )
}

function PlanStatus({ status }: { status: LinePlan['status'] }) {
  const tr = useTr()
  if (status === 'approved') return <Pill tone="pass">{tr('Approved')}</Pill>
  if (status === 'rejected') return <Pill tone="fail">{tr('Rejected')}</Pill>
  return <Pill tone="info">{tr('Draft')}</Pill>
}

function PlanCard({ title, side, names, ideal, max }: { title: string; side: PlanSide; names: Record<string, string>; ideal: number; max: number }) {
  const tr = useTr()
  return (
    <Card title={title} aside={<span className="muted small">{tr('cycle {x} min', { x: side.cycle_time_min.toFixed(2) })}</span>}>
      <HBars
        unit=" min"
        max={Math.max(max, ideal * 1.1)}
        target={ideal}
        targetLabel={tr('Ideal load per worker')}
        bars={side.assignments.map((a) => ({
          label: `S${a.station}: ${a.operation_ids.map((id) => names[id] ?? id).join(', ')}`,
          value: a.load_min,
          highlight: a.station === side.bottleneck_station,
        }))}
      />
    </Card>
  )
}

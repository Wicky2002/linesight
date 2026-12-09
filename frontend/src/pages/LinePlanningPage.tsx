import { useEffect, useState } from 'react'
import { errorMessage, type Source } from '../api/client'
import { Card, ErrorNote, HBars, PageHeader, Pill, SourceBadge, Spinner, Stat } from '../components/ui'
import { pct } from '../components/helpers'
import { decidePlan, getStyleOperations, planLine, type LinePlan, type Operation, type PlanSide } from '../modules/linePlanning'

const LINES = ['L1', 'L2']

export function LinePlanningPage() {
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
      <PageHeader title="Line planning" subtitle="Share operations between workers so no one becomes the bottleneck." />

      <Card title="Operations">
        <div className="form-row" style={{ marginBottom: '0.75rem' }}>
          <label>
            <span className="field-label">Style</span>
            <input value={styleId} onChange={(e) => setStyleId(e.target.value)} />
          </label>
          <label>
            <span className="field-label">Line</span>
            <select value={lineId} onChange={(e) => setLineId(e.target.value)}>
              {LINES.map((l) => (
                <option key={l}>{l}</option>
              ))}
            </select>
          </label>
          <label>
            <span className="field-label">Workers</span>
            <input type="number" min={1} max={60} value={workers} onChange={(e) => setWorkers(Number(e.target.value))} />
          </label>
          <div className="stat">
            <div className="stat-label">Total SMV</div>
            <div className="stat-value">{total.toFixed(2)}</div>
            <div className="stat-hint">ideal {(total / Math.max(workers, 1)).toFixed(2)} min / worker</div>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Operation</th>
                <th>Machine</th>
                <th className="num">SMV (min)</th>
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
                      aria-label={`SMV for ${o.name}`}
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
            {busy ? 'Planning…' : 'Balance the line'}
          </button>
          {busy && <Spinner label="OR-Tools is sharing the work" />}
        </div>
        <ErrorNote error={error} />
      </Card>

      {plan && (
        <>
          <div className="stats">
            <Stat label="Line efficiency" value={pct(plan.after.efficiency)} tone="pass" hint={`was ${pct(plan.before.efficiency)}`} />
            <Stat
              label="Polos per hour"
              value={plan.after.pieces_per_hour.toFixed(1)}
              tone="pass"
              hint={`was ${plan.before.pieces_per_hour.toFixed(1)} (+${pct(plan.after.pieces_per_hour / plan.before.pieces_per_hour - 1, 0)})`}
            />
            <Stat
              label="Slowest station now"
              value={`${plan.after.cycle_time_min.toFixed(2)} min`}
              hint={names[plan.after.bottleneck_operation_id] ?? plan.after.bottleneck_operation_id}
            />
            <Stat
              label="Bottleneck before"
              value={`${plan.before.cycle_time_min.toFixed(2)} min`}
              hint={`Station ${plan.before.bottleneck_station}`}
              tone="fail"
            />
          </div>

          <Card
            title="What changes"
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
                <button className="btn btn-success" onClick={() => void decide('approve')}>
                  Approve plan
                </button>
                <button className="btn btn-danger" onClick={() => void decide('reject')}>
                  Reject
                </button>
              </div>
            )}
          </Card>

          <div className="grid grid-2">
            {/* one scale for both, so the shorter bottleneck is visible */}
            <PlanCard title="Before" side={plan.before} names={names} ideal={plan.total_smv / plan.workers} max={Math.max(plan.before.cycle_time_min, plan.after.cycle_time_min) * 1.1} />
            <PlanCard title="After" side={plan.after} names={names} ideal={plan.total_smv / plan.workers} max={Math.max(plan.before.cycle_time_min, plan.after.cycle_time_min) * 1.1} />
          </div>
        </>
      )}
    </>
  )
}

function PlanStatus({ status }: { status: LinePlan['status'] }) {
  if (status === 'approved') return <Pill tone="pass">Approved</Pill>
  if (status === 'rejected') return <Pill tone="fail">Rejected</Pill>
  return <Pill tone="info">Draft</Pill>
}

function PlanCard({ title, side, names, ideal, max }: { title: string; side: PlanSide; names: Record<string, string>; ideal: number; max: number }) {
  return (
    <Card title={title} aside={<span className="muted small">cycle {side.cycle_time_min.toFixed(2)} min</span>}>
      <HBars
        unit=" min"
        max={Math.max(max, ideal * 1.1)}
        target={ideal}
        targetLabel="Ideal load per worker"
        bars={side.assignments.map((a) => ({
          label: `S${a.station}: ${a.operation_ids.map((id) => names[id] ?? id).join(', ')}`,
          value: a.load_min,
          highlight: a.station === side.bottleneck_station,
        }))}
      />
    </Card>
  )
}

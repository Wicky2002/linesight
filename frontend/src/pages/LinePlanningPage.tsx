import { useEffect, useState } from 'react'
import { errorMessage, type Source } from '../api/client'
import { Card, ErrorNote, HBars, PageHeader, Pill, SourceBadge, Spinner, Stat } from '../components/ui'
import { pct } from '../components/helpers'
import { decidePlan, getStyleOperations, planLine, type LinePlan, type Operation, type PlanSide } from '../modules/linePlanning'
import { useAuth } from '../auth/useAuth'

export function LinePlanningPage() {
  const { user } = useAuth()
  const [styleId, setStyleId] = useState('PT-01')
  const [styleName, setStyleName] = useState('')
  const [ops, setOps] = useState<Operation[]>([])
  const [workers, setWorkers] = useState(6)
  const [plan, setPlan] = useState<LinePlan | null>(null)
  const [source, setSource] = useState<Source | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    getStyleOperations(styleId)
      .then((r) => {
        if (!live) return
        setOps(r.data.operations)
        setStyleName(r.data.style_name)
      })
      .catch((e: unknown) => live && setError(errorMessage(e)))
    return () => {
      live = false
    }
  }, [styleId])

  const total = ops.reduce((s, o) => s + o.smv_min, 0)
  const names = Object.fromEntries(ops.map((o) => [o.id, o.name]))
  const canDecide = user?.role === 'engineer' || user?.role === 'manager' || user?.role === 'admin'

  async function run() {
    setBusy(true)
    setError(null)
    try {
      const r = await planLine({ styleId, workers, operations: ops })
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

      <Card title={`Operations${styleName ? `: ${styleName}` : ''}`}>
        <div className="form-row" style={{ marginBottom: '0.75rem' }}>
          <label>
            <span className="field-label">Style</span>
            <input value={styleId} onChange={(e) => setStyleId(e.target.value)} />
          </label>
          <label>
            <span className="field-label">Workers on the line</span>
            <input type="number" min={1} max={60} value={workers} onChange={(e) => setWorkers(Number(e.target.value))} />
          </label>
          <div className="stat">
            <div className="stat-label">Total SMV</div>
            <div className="stat-value">{total.toFixed(2)}</div>
            <div className="stat-hint">ideal load {(total / Math.max(workers, 1)).toFixed(2)} min / worker</div>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Operation</th>
                <th className="num">SMV (min)</th>
              </tr>
            </thead>
            <tbody>
              {ops.map((o, i) => (
                <tr key={o.id}>
                  <td>{o.name}</td>
                  <td className="num">
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      style={{ width: 90, textAlign: 'right' }}
                      value={o.smv_min}
                      onChange={(e) => setOps(ops.map((x, j) => (j === i ? { ...x, smv_min: Number(e.target.value) } : x)))}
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
            <Stat
              label="Line efficiency"
              value={pct(plan.after.efficiency)}
              tone="pass"
              hint={`was ${pct(plan.before.efficiency)}`}
            />
            <Stat
              label="Output per hour"
              value={plan.after.output_per_hour.toFixed(1)}
              tone="pass"
              hint={`was ${plan.before.output_per_hour.toFixed(1)} (+${pct(plan.after.output_per_hour / plan.before.output_per_hour - 1, 0)})`}
            />
            <Stat label="Bottleneck now" value={`${plan.after.bottleneck.load_min.toFixed(2)} min`} hint={plan.after.bottleneck.operation} />
            <Stat label="Bottleneck before" value={`${plan.before.bottleneck.load_min.toFixed(2)} min`} hint={plan.before.bottleneck.operation} tone="fail" />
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
            {canDecide && plan.status === 'proposed' && (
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
            <PlanCard title="Before" side={plan.before} names={names} ideal={plan.total_smv_min / plan.workers} />
            <PlanCard title="After" side={plan.after} names={names} ideal={plan.total_smv_min / plan.workers} />
          </div>
        </>
      )}
    </>
  )
}

function PlanStatus({ status }: { status: LinePlan['status'] }) {
  if (status === 'approved') return <Pill tone="pass">Approved</Pill>
  if (status === 'rejected') return <Pill tone="fail">Rejected</Pill>
  return <Pill tone="info">Proposed</Pill>
}

function PlanCard({ title, side, names, ideal }: { title: string; side: PlanSide; names: Record<string, string>; ideal: number }) {
  return (
    <Card title={title} aside={<span className="muted small">cycle {side.cycle_time_min.toFixed(2)} min</span>}>
      <HBars
        unit=" min"
        max={Math.max(side.cycle_time_min, ideal) * 1.25}
        target={ideal}
        targetLabel="Ideal load per worker"
        bars={side.stations.map((s) => ({
          label: `${s.worker}: ${s.operations.map((id) => names[id] ?? id).join(', ')}`,
          value: s.load_min,
          highlight: s.worker === side.bottleneck.worker,
        }))}
      />
    </Card>
  )
}

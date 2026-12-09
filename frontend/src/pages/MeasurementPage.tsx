import { useEffect, useState, type FormEvent } from 'react'
import { errorMessage, type Source } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { Card, ErrorNote, FileField, PageHeader, Pill, SourceBadge, Spinner, Stat, Verdict } from '../components/ui'
import { pct, useObjectUrl } from '../components/helpers'
import { AnnotatedImage, Ruler } from '../components/AnnotatedImage'
import { POINT_LABELS, checkGarment, decideBatch, listBatches, type Batch, type MeasurementCheck } from '../modules/measurement'

const LINES = ['L1', 'L2']
const SIZES = ['M', 'L']
const COLORS: Record<string, string> = { pass: '#1f7a4d', fail: '#c0362c', check_by_hand: '#9a6100' }
/** Share of pieces that must pass (styles.batch_pass_threshold in the seed). */
const PASS_THRESHOLD = 0.9

export function MeasurementPage() {
  const { user } = useAuth()
  const canDecide = user?.role === 'manager' || user?.role === 'merchandiser' || user?.role === 'admin'

  const [photo, setPhoto] = useState<File | null>(null)
  const [styleId, setStyleId] = useState('ST-1042')
  const [lineId, setLineId] = useState('L1')
  const [size, setSize] = useState('L')
  const [batchId, setBatchId] = useState('B-102')
  const [check, setCheck] = useState<MeasurementCheck | null>(null)
  const [source, setSource] = useState<Source | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [batches, setBatches] = useState<Batch[]>([])
  const [batchSource, setBatchSource] = useState<Source | null>(null)
  const photoUrl = useObjectUrl(photo)

  useEffect(() => {
    listBatches()
      .then((r) => {
        setBatches(r.data)
        setBatchSource(r.source)
      })
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [])

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!photo) return
    setBusy(true)
    setError(null)
    setCheck(null)
    try {
      const r = await checkGarment({ photo, styleId, lineId, size, batchId })
      setCheck(r.data)
      setSource(r.source)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function decide(batch: Batch, decision: 'ship' | 'hold') {
    try {
      const r = await decideBatch(batch, decision)
      setBatches((bs) => bs.map((b) => (b.id === batch.id ? r.data : b)))
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  const measured = batches.reduce((s, b) => s + b.pieces_measured, 0)
  const passed = batches.reduce((s, b) => s + b.pieces_passed, 0)

  return (
    <>
      <PageHeader title="Final measurement" subtitle="Lay the garment flat on the marker mat and take one photo from above." />

      <div className="grid grid-2">
        <Card title="1. Photo on the mat">
          <form className="form" onSubmit={submit}>
            <FileField label="Garment on the measuring mat" accept="image/*" file={photo} onChange={setPhoto} />
            <div className="form-row">
              <label>
                <span className="field-label">Style</span>
                <input value={styleId} onChange={(e) => setStyleId(e.target.value)} required />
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
                <span className="field-label">Size</span>
                <select value={size} onChange={(e) => setSize(e.target.value)}>
                  {SIZES.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
              <label>
                <span className="field-label">Batch</span>
                <input value={batchId} onChange={(e) => setBatchId(e.target.value)} required />
              </label>
            </div>
            <div className="row">
              <button className="btn btn-primary" disabled={!photo || busy}>
                {busy ? 'Measuring…' : 'Measure'}
              </button>
              {busy && <Spinner label="Finding markers and points" />}
            </div>
            <ErrorNote error={error} />
          </form>
        </Card>

        <Card
          title="2. Result"
          aside={
            <div className="row">
              <SourceBadge source={source} />
              {check && <Verdict value={check.result} />}
            </div>
          }
        >
          {!check && <p className="empty">Add a photo to measure the garment.</p>}
          {check && (
            <>
              {check.check_by_hand && (
                <p className="notice">Measure this one by hand{check.reasons.length ? `: ${check.reasons.join('; ')}` : '.'}</p>
              )}
              {(check.annotated_image || photoUrl) && (
                <AnnotatedImage src={check.annotated_image ?? photoUrl ?? ''} alt="Measured garment">
                  {!check.annotated_image &&
                    check.measurements.map((m) => (
                      <Ruler key={m.point} points={m.points} color={COLORS[m.result]} label={m.value_cm !== null ? `${m.value_cm} cm` : '?'} />
                    ))}
                </AnnotatedImage>
              )}
              <p className="muted small">
                {check.markers_found} of 4 markers found
                {check.scale_px_per_cm ? ` · ${check.scale_px_per_cm.toFixed(1)} px/cm` : ''}
              </p>
            </>
          )}
        </Card>
      </div>

      {check && (
        <Card title={`Against the size chart (${check.size})`}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Point</th>
                  <th className="num">Measured</th>
                  <th className="num">Spec</th>
                  <th className="num">Difference</th>
                  <th className="num">Tolerance</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {check.measurements.map((m) => (
                  <tr key={m.point}>
                    <td>{POINT_LABELS[m.point] ?? m.point}</td>
                    <td className="num">{m.value_cm !== null ? `${m.value_cm.toFixed(1)} cm` : '—'}</td>
                    <td className="num">{m.spec_cm.toFixed(1)} cm</td>
                    <td className="num">{m.diff_cm !== null ? `${m.diff_cm > 0 ? '+' : ''}${m.diff_cm.toFixed(1)} cm` : '—'}</td>
                    <td className="num">±{m.tolerance_cm.toFixed(1)} cm</td>
                    <td>
                      <Verdict value={m.result} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {check.notes && <p className="explain">{check.notes}</p>}
        </Card>
      )}

      <Card title="Batches" aside={<SourceBadge source={batchSource} />}>
        <div className="stats">
          <Stat label="Pieces measured" value={measured} />
          <Stat label="Pass rate" value={measured ? pct(passed / measured) : '—'} tone={measured && passed / measured < PASS_THRESHOLD ? 'fail' : 'pass'} />
          <Stat label="Waiting for a decision" value={batches.filter((b) => b.ship_decision === 'pending').length} tone="check" />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Batch</th>
                <th>Line</th>
                <th>Size</th>
                <th className="num">Pass rate</th>
                <th>Out of tolerance</th>
                <th>Check</th>
                <th>Decision</th>
              </tr>
            </thead>
            <tbody>
              {batches.map((b) => (
                <tr key={b.id}>
                  <td>
                    <strong>{b.id}</strong>
                  </td>
                  <td>{b.line_id}</td>
                  <td>{b.size}</td>
                  <td className="num">
                    {pct(b.pass_rate, 0)} <span className="muted small">({b.pieces_passed}/{b.pieces_measured})</span>
                  </td>
                  <td className="small">
                    {b.failed_points.map((f) => `${POINT_LABELS[f.point] ?? f.point} ${f.worst_cm} cm (spec ${f.spec_cm} ±${f.tolerance_cm})`).join('; ') || '—'}
                  </td>
                  <td>
                    <Verdict value={b.status} />
                  </td>
                  <td>
                    {b.status === 'measuring' ? (
                      <span className="small muted">
                        {b.pieces_measured} of {b.sample_size ?? 5} measured
                      </span>
                    ) : b.ship_decision === 'pending' && canDecide ? (
                      <div className="row">
                        <button className="btn btn-sm btn-success" onClick={() => void decide(b, 'ship')}>
                          Ship
                        </button>
                        <button className="btn btn-sm btn-danger" onClick={() => void decide(b, 'hold')}>
                          Hold
                        </button>
                      </div>
                    ) : (
                      <Pill tone={b.ship_decision === 'ship' ? 'pass' : b.ship_decision === 'hold' ? 'fail' : 'check'}>
                        {b.ship_decision === 'pending' ? 'Manager decides' : b.ship_decision === 'ship' ? 'Ship' : 'Hold'}
                      </Pill>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">A batch passes when at least {pct(PASS_THRESHOLD, 0)} of its pieces are within tolerance on every point.</p>
      </Card>
    </>
  )
}

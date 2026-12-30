import { useTr } from '../i18n'
import { useEffect, useState, type FormEvent } from 'react'
import { errorMessage, type Source } from '../api/client'
import { useAuth } from '../auth/useAuth'
import { Card, ErrorNote, FileField, PageHeader, Pill, SourceBadge, Spinner, Stat, Verdict } from '../components/ui'
import { pct, useObjectUrl } from '../components/helpers'
import { AnnotatedImage, Ruler } from '../components/AnnotatedImage'
import { POINT_LABELS, checkGarment, decideBatch, getAqlPlan, listBatches, type AqlPlan, type Batch, type MeasurementCheck } from '../modules/measurement'
import { LineSelect, StyleSelect } from '../components/pickers'
import { useLineName } from '../components/useCatalog'

const SIZES = ['M', 'L']
const COLORS: Record<string, string> = { pass: '#1f7a4d', fail: '#c0362c', check_by_hand: '#9a6100' }
/** Share of pieces that must pass (styles.batch_pass_threshold in the seed). */
const PASS_THRESHOLD = 0.9

export function MeasurementPage() {
  const tr = useTr()
  const lineName = useLineName()
  const { user } = useAuth()
  const canDecide = user?.role === 'manager' || user?.role === 'merchandiser' || user?.role === 'admin'

  const [photo, setPhoto] = useState<File | null>(null)
  const [styleId, setStyleId] = useState('ST-1042')
  const [lineId, setLineId] = useState('L1')
  const [size, setSize] = useState('L')
  const [batchId, setBatchId] = useState('B-102')
  const [lotSize, setLotSize] = useState('')
  const [visual, setVisual] = useState<'none' | 'minor' | 'major'>('none')
  const [plan, setPlan] = useState<AqlPlan | null>(null)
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

  useEffect(() => {
    const n = Number(lotSize)
    if (!Number.isInteger(n) || n < 2) return
    let live = true
    const t = window.setTimeout(() => {
      getAqlPlan(n)
        .then((p) => live && setPlan(p))
        .catch(() => live && setPlan(null))
    }, 300)
    return () => {
      live = false
      window.clearTimeout(t)
    }
  }, [lotSize])
  const shownPlan = Number(lotSize) >= 2 ? plan : null

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!photo) return
    setBusy(true)
    setError(null)
    setCheck(null)
    try {
      const r = await checkGarment({ photo, styleId, lineId, size, batchId, lotSize: Number(lotSize) || null, visualDefect: visual })
      setCheck(r.data)
      setSource(r.source)
      const updated = r.data.batch
      if (updated) setBatches((bs) => [updated, ...bs.filter((b) => b.id !== updated.id)])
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
      <PageHeader title={tr('Final measurement')} subtitle={tr('Lay the garment flat on the marker mat and take one photo from above.')} />

      <div className="grid grid-2">
        <Card title={tr('1. Photo on the mat')}>
          <form className="form" onSubmit={submit}>
            <FileField label={tr('Garment on the measuring mat')} accept="image/*" file={photo} onChange={setPhoto} />
            <div className="form-row">
              <label>
                <span className="field-label">{tr('Style')}</span>
                <StyleSelect value={styleId} onChange={setStyleId} />
              </label>
              <label>
                <span className="field-label">{tr('Line')}</span>
                <LineSelect value={lineId} onChange={setLineId} />
              </label>
              <label>
                <span className="field-label">{tr('Size')}</span>
                <select value={size} onChange={(e) => setSize(e.target.value)}>
                  {SIZES.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
              <label>
                <span className="field-label">{tr('Batch')}</span>
                <input value={batchId} onChange={(e) => setBatchId(e.target.value)} required />
              </label>
            </div>
            <div className="form-row">
              <label>
                <span className="field-label">{tr('Lot size (new batch: judge by AQL)')}</span>
                <input type="number" min={2} value={lotSize} placeholder="e.g. 280" onChange={(e) => setLotSize(e.target.value)} />
              </label>
              <label>
                <span className="field-label">{tr('Visual defect seen')}</span>
                <select value={visual} onChange={(e) => setVisual(e.target.value as typeof visual)}>
                  <option value="none">{tr('None')}</option>
                  <option value="minor">{tr('Minor')}</option>
                  <option value="major">{tr('Major')}</option>
                </select>
              </label>
            </div>
            {shownPlan && (
              <p className="muted small">{tr('ISO 2859-1, level II: lot {lot_size} is code {code_letter}. Check {sample_size} pieces; reject at {reject} major (AQL {aql}) or {reject2} minor (AQL {aql2}).', { lot_size: shownPlan.lot_size, code_letter: shownPlan.code_letter, sample_size: shownPlan.sample_size, reject: shownPlan.major.reject, aql: shownPlan.major.aql, reject2: shownPlan.minor.reject, aql2: shownPlan.minor.aql })}</p>
            )}
            <div className="row">
              <button className="btn btn-primary" disabled={!photo || busy}>
                {busy ? tr('Measuring…') : tr('Measure')}
              </button>
              {busy && <Spinner label={tr('Finding markers and points')} />}
            </div>
            <ErrorNote error={error} />
          </form>
        </Card>

        <Card
          title={tr('2. Result')}
          aside={
            <div className="row">
              <SourceBadge source={source} />
              {check && <Verdict value={check.result} />}
            </div>
          }
        >
          {!check && <p className="empty">{tr('Add a photo to measure the garment.')}</p>}
          {check && (
            <>
              {check.check_by_hand && (
                <p className="notice">{tr('Measure this one by hand{x}', { x: check.reasons.length ? `: ${check.reasons.join('; ')}` : '.' })}</p>
              )}
              {check.batch?.aql && (
                <p className={check.batch.aql.verdict === 'reject' ? 'notice' : 'explain'}>
                  <strong>{tr('Batch {id}:', { id: check.batch.id })}</strong> {check.batch.aql.message}
                </p>
              )}
              {(check.annotated_image || photoUrl) && (
                <AnnotatedImage src={check.annotated_image ?? photoUrl ?? ''} alt={tr('Measured garment')}>
                  {!check.annotated_image &&
                    check.measurements.map((m) => (
                      <Ruler
                        key={m.point}
                        points={m.points}
                        color={COLORS[m.result]}
                        label={m.value_cm !== null ? `${m.value_cm}${m.uncertainty_cm ? ` ± ${m.uncertainty_cm.toFixed(1)}` : ''} cm` : '?'}
                      />
                    ))}
                </AnnotatedImage>
              )}
              <p className="muted small">{tr('{markers_found} of 4 markers found{x}', { markers_found: check.markers_found, x: check.scale_px_per_cm ? ` ${tr('· {x} px/cm', { x: check.scale_px_per_cm.toFixed(1) })}` : '' })}</p>
            </>
          )}
        </Card>
      </div>

      {check && (
        <Card title={tr('Against the size chart ({size})', { size: check.size })}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{tr('Point')}</th>
                  <th className="num">{tr('Measured')}</th>
                  <th className="num">{tr('Spec')}</th>
                  <th className="num">{tr('Difference')}</th>
                  <th className="num">{tr('Tolerance')}</th>
                  <th>{tr('Edges')}</th>
                  <th>{tr('Result')}</th>
                </tr>
              </thead>
              <tbody>
                {check.measurements.map((m) => (
                  <tr key={m.point}>
                    <td>{tr(POINT_LABELS[m.point] ?? m.point)}</td>
                    <td className="num">{m.value_cm !== null ? `${m.value_cm.toFixed(1)}${m.uncertainty_cm ? ` ± ${m.uncertainty_cm.toFixed(1)}` : ''} cm` : '—'}</td>
                    <td className="num">{m.spec_cm.toFixed(1)} cm</td>
                    <td className="num">{m.diff_cm !== null ? `${m.diff_cm > 0 ? '+' : ''}${m.diff_cm.toFixed(1)} cm` : '—'}</td>
                    <td className="num">±{m.tolerance_cm.toFixed(1)} cm</td>
                    <td className="small muted">
                      {m.snapped ? tr('{n} of 2 snapped', { n: m.snapped.filter(Boolean).length }) : '—'}
                      {m.gemini_cm != null && m.value_cm != null && Math.abs(m.gemini_cm - m.value_cm) >= 0.1
                        ? ` ${tr('(moved {x} cm)', { x: (m.value_cm - m.gemini_cm > 0 ? '+' : '') + (m.value_cm - m.gemini_cm).toFixed(1) })}`
                        : ''}
                    </td>
                    <td>{m.too_close ? <Pill tone="check">{tr('Too close to call')}</Pill> : <Verdict value={m.result} />}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {check.notes && <p className="explain">{check.notes}</p>}
          <p className="muted small">{tr("± is the 95% band from how sharp each edge is and how well the mat markers fit. Each end is moved to the garment's edge when one is clear. When the band crosses a tolerance limit, a person measures that point.")}</p>
        </Card>
      )}

      <Card title={tr('Batches')} aside={<SourceBadge source={batchSource} />}>
        <div className="stats">
          <Stat label={tr('Pieces measured')} value={measured} />
          <Stat label={tr('Pass rate')} value={measured ? pct(passed / measured) : '—'} tone={measured && passed / measured < PASS_THRESHOLD ? 'fail' : 'pass'} />
          <Stat label={tr('Waiting for a decision')} value={batches.filter((b) => b.ship_decision === 'pending').length} tone="check" />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{tr('Batch')}</th>
                <th>{tr('Line')}</th>
                <th>{tr('Size')}</th>
                <th className="num">{tr('Pass rate')}</th>
                <th>{tr('Out of tolerance')}</th>
                <th>{tr('Check')}</th>
                <th>{tr('Decision')}</th>
              </tr>
            </thead>
            <tbody>
              {batches.map((b) => (
                <tr key={b.id}>
                  <td>
                    <strong>{b.id}</strong>
                  </td>
                  <td>{lineName(b.line_id)}</td>
                  <td>{b.size}</td>
                  <td className="num">
                    {pct(b.pass_rate, 0)}{' '}
                    <span className="muted small">
                      ({b.pieces_passed}/{b.pieces_measured})
                    </span>
                  </td>
                  <td className="small">
                    {b.failed_points.map((f) => `${tr(POINT_LABELS[f.point] ?? f.point)} ${f.worst_cm} cm (${tr('spec {x}', { x: f.spec_cm })} ±${f.tolerance_cm})`).join('; ') || '—'}
                  </td>
                  <td>
                    <Verdict value={b.status} />
                  </td>
                  <td>
                    {b.status === 'measuring' ? (
                      <span className="small muted">
                        {b.aql
                          ? tr('Check {more_to_check} more (AQL: {x} major, {x2} minor)', { more_to_check: b.aql.more_to_check, x: b.majors ?? 0, x2: b.minors ?? 0 })
                          : tr('{pieces_measured} of {x} measured', { pieces_measured: b.pieces_measured, x: b.sample_size ?? 5 })}
                      </span>
                    ) : b.ship_decision === 'pending' && canDecide ? (
                      <div className="row">
                        <button className="btn btn-sm btn-success" onClick={() => void decide(b, 'ship')}>{tr('Ship')}</button>
                        <button className="btn btn-sm btn-danger" onClick={() => void decide(b, 'hold')}>{tr('Hold')}</button>
                      </div>
                    ) : (
                      <Pill tone={b.ship_decision === 'ship' ? 'pass' : b.ship_decision === 'hold' ? 'fail' : 'check'}>
                        {b.ship_decision === 'pending' ? tr('Manager decides') : b.ship_decision === 'ship' ? tr('Ship') : tr('Hold')}
                      </Pill>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">{tr('A batch passes when at least {x} of its pieces are within tolerance on every point, or, when it has a lot size, by AQL (ISO 2859-1, level II, 2.5 major / 4.0 minor): rejected as soon as a count reaches the reject number, accepted once the sample is done.', { x: pct(PASS_THRESHOLD, 0) })}</p>
      </Card>
    </>
  )
}

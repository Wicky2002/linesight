import { dateLocale, useTr } from '../i18n'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { errorMessage, type Source } from '../api/client'
import { Card, ErrorNote, FileField, PageHeader, Pill, SourceBadge, Spinner, Verdict } from '../components/ui'
import { useObjectUrl } from '../components/helpers'
import { AnnotatedImage, Box } from '../components/AnnotatedImage'
import { getStyleOperations, type Operation } from '../modules/styles'
import { DEFECT_LABELS, checkPiece, listInspections, normalizeInspection, type Defect, type Inspection } from '../modules/quality'
import { AnomalyOverlay, ModelCard, OfflineCard, ReviewBar, ScreeningNote } from '../components/QualityExtras'
import { checkOffline, queue, savedModel, type AnomalyModel } from '../modules/anomaly'
import { useAuth } from '../auth/useAuth'
import { OperatorNote } from '../components/OperatorNote'
import { InspectorVoice } from '../components/InspectorVoice'
import { LineSelect, StyleSelect } from '../components/pickers'
import { useLineName } from '../components/useCatalog'

const SEVERITY_COLOR: Record<Defect['severity'], string> = { minor: '#9a6100', major: '#c0362c', critical: '#7a1010' }

export function QualityPage() {
  const tr = useTr()
  const lineName = useLineName()
  const [piece, setPiece] = useState<File | null>(null)
  const [golden, setGolden] = useState<File | null>(null)
  const [styleId, setStyleId] = useState('ST-1042')
  const [lineId, setLineId] = useState('L1')
  const [ops, setOps] = useState<Operation[]>([])

  const [result, setResult] = useState<Inspection | null>(null)
  const [source, setSource] = useState<Source | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [recent, setRecent] = useState<Inspection[]>([])
  const [recentSource, setRecentSource] = useState<Source | null>(null)
  const pieceUrl = useObjectUrl(piece)
  const { user } = useAuth()
  const [model, setModel] = useState<AnomalyModel | null>(() => savedModel('ST-1042'))
  const [offline, setOffline] = useState(() => typeof navigator !== 'undefined' && !navigator.onLine && Boolean(savedModel('ST-1042')))

  useEffect(() => {
    const down = () => savedModel(styleId) && setOffline(true)
    window.addEventListener('offline', down)
    return () => window.removeEventListener('offline', down)
  }, [styleId])

  useEffect(() => {
    let live = true
    getStyleOperations(styleId)
      .then((r) => live && setOps(r.data))
      .catch(() => live && setOps([]))
    return () => {
      live = false
    }
  }, [styleId])

  const loadRecent = useCallback(() => {
    listInspections(lineId)
      .then((r) => {
        setRecent(r.data)
        setRecentSource(r.source)
      })
      .catch((e: unknown) => setError(errorMessage(e)))
  }, [lineId])

  useEffect(loadRecent, [loadRecent])

  const opName = (id: string | null) => (id ? (ops.find((o) => o.id === id)?.name ?? id) : '—')

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (offline && piece && model) {
      setBusy(true)
      setError(null)
      try {
        const a = await checkOffline(model, piece)
        const now = new Date().toISOString()
        queue({ style_id: styleId, line_id: lineId, checked_at: now, flagged: a.flagged, score: a.score, threshold: a.threshold, box: a.box })
        setResult(
          normalizeInspection({
            id: `offline-${now}`,
            style_id: styleId,
            line_id: lineId,
            created_at: now,
            result: a.flagged ? 'check_by_hand' : 'pass',
            check_by_hand: a.flagged,
            confidence: Math.max(0, 1 - a.ratio / 2),
            reasons: a.flagged ? ['The offline model found something unusual: look at the marked area.'] : [],
            notes: 'Checked on this device with no network; saved to send later.',
            anomaly: { ...a, ratio: a.ratio },
            screened_by: 'anomaly',
            source: 'offline',
          }),
        )
        setSource(null)
      } catch (err) {
        setError(errorMessage(err))
      } finally {
        setBusy(false)
      }
      return
    }
    if (!piece || !golden) return
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const r = await checkPiece({ piece, golden, styleId, lineId })
      setResult(r.data)
      setSource(r.source)
      if (r.source === 'api') loadRecent()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title={tr('Quality check')}
        subtitle={tr('Compare a piece with the golden sample. An anomaly model trained on good pieces looks first; Gemini names the defect and the step that likely caused it.')}
      />

      <div className="grid grid-2">
        <Card title={tr('1. Photos')}>
          <form className="form" onSubmit={submit}>
            <div className="form-row">
              <FileField label={tr('Piece to check')} accept="image/*" file={piece} onChange={setPiece} />
              {!offline && <FileField label={tr('Golden sample (same view)')} accept="image/*" file={golden} onChange={setGolden} />}
            </div>
            <div className="form-row">
              <label>
                <span className="field-label">{tr('Style')}</span>
                <StyleSelect value={styleId} onChange={setStyleId} />
              </label>
              <label>
                <span className="field-label">{tr('Line')}</span>
                <LineSelect value={lineId} onChange={setLineId} />
              </label>
            </div>
            <div className="row">
              <button className="btn btn-primary" disabled={!piece || (!golden && !offline) || busy}>
                {busy ? tr('Checking…') : offline ? tr('Check on this device') : tr('Check this piece')}
              </button>
              {busy && <Spinner label={offline ? tr('The model is looking for anything unusual') : tr('Checking the piece')} />}
            </div>
            <p className="muted small">{tr("Photos aren't stored. Only the result is saved.")}</p>
            <ErrorNote error={error} />
          </form>
        </Card>

        <Card
          title={tr('2. Result')}
          aside={
            <div className="row">
              <SourceBadge source={source} />
              {result && <Verdict value={result.result} />}
            </div>
          }
        >
          {!result && <p className="empty">{tr('Add both photos to check the piece.')}</p>}
          {result && (
            <>
              {result.check_by_hand && (
                <p className="notice">{tr('Check this piece by hand{x}', { x: result.reasons.length ? `: ${result.reasons.join('; ')}` : '.' })}</p>
              )}
              {pieceUrl && (
                <AnnotatedImage src={pieceUrl} alt={tr('Checked piece')}>
                  {result.anomaly && <AnomalyOverlay anomaly={result.anomaly} />}
                  {result.defects.map((d, i) => (d.box_2d.length === 4 ? <Box key={i} box={d.box_2d} color={SEVERITY_COLOR[d.severity]} label={`${i + 1}`} /> : null))}
                </AnnotatedImage>
              )}
              <ScreeningNote result={result} />
              {result.likely_operation_id && (
                <p className="explain">{tr('Most likely caused at')}{' '}<strong>{opName(result.likely_operation_id)}</strong>. {result.notes}
                </p>
              )}
              {!result.likely_operation_id && result.notes && <p className="explain">{result.notes}</p>}
              <p className="muted small">{tr('Confidence {x}%', { x: Math.round(result.confidence * 100) })}</p>
              {source === 'api' && (
                <ReviewBar
                  inspection={result}
                  onDone={(i) => {
                    setResult(i)
                    loadRecent()
                  }}
                />
              )}
              <OperatorNote key={result.id} inspection={result} step={result.likely_operation_id ? opName(result.likely_operation_id) : null} />
            </>
          )}
        </Card>
      </div>

      {result && result.defects.length > 0 && (
        <Card title={tr('Defects ({n})', { n: result.defects.length })}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>{tr('Defect')}</th>
                  <th>{tr('Severity')}</th>
                  <th>{tr('Likely step')}</th>
                  <th>{tr('What Gemini saw')}</th>
                  <th className="num">{tr('Confidence')}</th>
                </tr>
              </thead>
              <tbody>
                {result.defects.map((d, i) => (
                  <tr key={i}>
                    <td>{i + 1}</td>
                    <td>{tr(DEFECT_LABELS[d.type] ?? d.type)}</td>
                    <td>
                      <Pill tone={d.severity === 'minor' ? 'check' : 'fail'}>{tr(d.severity)}</Pill>
                    </td>
                    <td>{opName(d.likely_operation_id)}</td>
                    <td className="small">{d.description}</td>
                    <td className="num">{Math.round(d.confidence * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">{tr('Minor defects are listed but the piece can still pass. Any major or critical defect fails it.')}</p>
        </Card>
      )}

      {['inspector', 'admin'].includes(user?.role ?? '') && <InspectorVoice styleId={styleId} lineId={lineId} ops={ops} onSaved={loadRecent} />}

      <div className="grid grid-2">
        <ModelCard styleId={styleId} canTrain={['engineer', 'manager', 'admin'].includes(user?.role ?? '')} />
        <OfflineCard styleId={styleId} offline={offline} setOffline={setOffline} model={model} setModel={setModel} />
      </div>

      <Card title={tr('Recent checks on {x}', { x: lineName(lineId) })} aside={<SourceBadge source={recentSource} />}>
        {recent.length === 0 ? (
          <p className="empty">{tr('No checks yet today.')}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{tr('Time')}</th>
                  <th>{tr('Result')}</th>
                  <th>{tr('Defects')}</th>
                  <th>{tr('Likely step')}</th>
                  <th>{tr('Note')}</th>
                  <th>{tr('Reviewed')}</th>
                </tr>
              </thead>
              <tbody>
                {recent.map((i) => (
                  <tr key={i.id}>
                    <td className="small">{new Date(i.created_at).toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })}</td>
                    <td>
                      <Verdict value={i.result} />
                    </td>
                    <td className="small">{i.defects.map((d) => tr(DEFECT_LABELS[d.type] ?? d.type)).join(', ') || '—'}</td>
                    <td className="small">{opName(i.likely_operation_id)}</td>
                    <td className="small muted">{i.reasons.join('; ') || i.notes}</td>
                    <td className="small">{i.review ? (i.review.agreed ? tr('Agreed') : i.review.true_result === 'pass' ? tr('Corrected: pass') : tr('Corrected: fail')) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  )
}

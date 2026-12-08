import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { errorMessage, type Source } from '../api/client'
import { Card, ErrorNote, FileField, PageHeader, Pill, SourceBadge, Spinner, Verdict } from '../components/ui'
import { useObjectUrl } from '../components/helpers'
import { AnnotatedImage, Box } from '../components/AnnotatedImage'
import { getStyleOperations, type Operation } from '../modules/styles'
import { DEFECT_LABELS, checkPiece, listInspections, type Defect, type Inspection } from '../modules/quality'

const LINES = ['L1', 'L2']
const SEVERITY_COLOR: Record<Defect['severity'], string> = { minor: '#9a6100', major: '#c0362c', critical: '#7a1010' }

export function QualityPage() {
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
      <PageHeader title="Quality check" subtitle="Compare a piece with the golden sample. Gemini finds defects and the step that likely caused them." />

      <div className="grid grid-2">
        <Card title="1. Photos">
          <form className="form" onSubmit={submit}>
            <div className="form-row">
              <FileField label="Piece to check" accept="image/*" file={piece} onChange={setPiece} />
              <FileField label="Golden sample (same view)" accept="image/*" file={golden} onChange={setGolden} />
            </div>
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
            </div>
            <div className="row">
              <button className="btn btn-primary" disabled={!piece || !golden || busy}>
                {busy ? 'Checking…' : 'Check this piece'}
              </button>
              {busy && <Spinner label="Gemini is comparing the photos" />}
            </div>
            <p className="muted small">Photos aren't stored. Only the result is saved.</p>
            <ErrorNote error={error} />
          </form>
        </Card>

        <Card
          title="2. Result"
          aside={
            <div className="row">
              <SourceBadge source={source} />
              {result && <Verdict value={result.result} />}
            </div>
          }
        >
          {!result && <p className="empty">Add both photos to check the piece.</p>}
          {result && (
            <>
              {result.check_by_hand && (
                <p className="notice">
                  Check this piece by hand{result.reasons.length ? `: ${result.reasons.join('; ')}` : '.'}
                </p>
              )}
              {pieceUrl && (
                <AnnotatedImage src={pieceUrl} alt="Checked piece">
                  {result.defects.map((d, i) =>
                    d.box_2d.length === 4 ? <Box key={i} box={d.box_2d} color={SEVERITY_COLOR[d.severity]} label={`${i + 1}`} /> : null,
                  )}
                </AnnotatedImage>
              )}
              {result.likely_operation_id && (
                <p className="explain">
                  Most likely caused at <strong>{opName(result.likely_operation_id)}</strong>. {result.notes}
                </p>
              )}
              {!result.likely_operation_id && result.notes && <p className="explain">{result.notes}</p>}
              <p className="muted small">Confidence {Math.round(result.confidence * 100)}%</p>
            </>
          )}
        </Card>
      </div>

      {result && result.defects.length > 0 && (
        <Card title={`Defects (${result.defects.length})`}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Defect</th>
                  <th>Severity</th>
                  <th>Likely step</th>
                  <th>What Gemini saw</th>
                  <th className="num">Confidence</th>
                </tr>
              </thead>
              <tbody>
                {result.defects.map((d, i) => (
                  <tr key={i}>
                    <td>{i + 1}</td>
                    <td>{DEFECT_LABELS[d.type] ?? d.type}</td>
                    <td>
                      <Pill tone={d.severity === 'minor' ? 'check' : 'fail'}>{d.severity}</Pill>
                    </td>
                    <td>{opName(d.likely_operation_id)}</td>
                    <td className="small">{d.description}</td>
                    <td className="num">{Math.round(d.confidence * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">Minor defects are listed but the piece can still pass. Any major or critical defect fails it.</p>
        </Card>
      )}

      <Card title={`Recent checks on ${lineId}`} aside={<SourceBadge source={recentSource} />}>
        {recent.length === 0 ? (
          <p className="empty">No checks yet today.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Result</th>
                  <th>Defects</th>
                  <th>Likely step</th>
                  <th>Note</th>
                </tr>
              </thead>
              <tbody>
                {recent.map((i) => (
                  <tr key={i.id}>
                    <td className="small">{new Date(i.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</td>
                    <td>
                      <Verdict value={i.result} />
                    </td>
                    <td className="small">{i.defects.map((d) => DEFECT_LABELS[d.type] ?? d.type).join(', ') || '—'}</td>
                    <td className="small">{opName(i.likely_operation_id)}</td>
                    <td className="small muted">{i.reasons.join('; ') || i.notes}</td>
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

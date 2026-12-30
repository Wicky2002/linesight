/** Quality page parts: the anomaly heatmap, the review bar, offline checking and the model card. */
import { useTr } from '../i18n'
import { useCallback, useEffect, useState } from 'react'
import { errorMessage } from '../api/client'
import { Card, DropZone, ErrorNote, Pill, Spinner, Stat } from './ui'
import { ChartCard, ColumnChart } from './charts'
import { formatPct } from './chartMath'
import { DEFECT_LABELS, getScores, reviewInspection, type Inspection, type QualityScores } from '../modules/quality'
import { downloadModel, flushQueue, listModels, queued, trainModel, type AnomalyModel, type AnomalySummary } from '../modules/anomaly'

/** Shade the patches the anomaly model found unusual (ratio > 0.6), and box the flagged area. */
export function AnomalyOverlay({ anomaly }: { anomaly: NonNullable<Inspection['anomaly']> }) {
  const grid = anomaly.grid ?? 0
  const cells = anomaly.heatmap ?? []
  if (!grid) return null
  // Overlapping patches: draw each at its stride position, a cell 1000/grid wide.
  const w = 1000 / grid
  return (
    <g>
      {cells.map((v, i) =>
        v > 0.6 ? <rect key={i} x={(i % grid) * w} y={Math.floor(i / grid) * w} width={w} height={w} fill="var(--fail-mark)" opacity={Math.min(0.45, (v - 0.6) * 0.5)} /> : null,
      )}
      {anomaly.box && (
        <rect
          x={anomaly.box[1]}
          y={anomaly.box[0]}
          width={anomaly.box[3] - anomaly.box[1]}
          height={anomaly.box[2] - anomaly.box[0]}
          fill="none"
          stroke="var(--fail-mark)"
          strokeWidth={3}
          strokeDasharray="10 6"
          vectorEffect="non-scaling-stroke"
        />
      )}
    </g>
  )
}

const ZOOMED = 'The anomaly model looked first; Gemini checked the flagged area (dashed box), zoomed in.'
const WHOLE = 'The anomaly model looked first; Gemini checked the whole piece.'
const SCREEN_TEXT: Record<'gemini' | 'anomaly', string> = {
  gemini: 'Checked by Gemini.',
  anomaly: 'Passed by the anomaly model alone: it has proved it catches defects on this style, so Gemini was not asked.',
}

export function ScreeningNote({ result }: { result: Inspection }) {
  const tr = useTr()
  if (!result.screened_by) return null
  const a = result.anomaly
  let text = result.screened_by === 'anomaly+gemini' ? (a?.flagged ? ZOOMED : WHOLE) : SCREEN_TEXT[result.screened_by]
  if (result.source === 'offline')
    text = a?.flagged
      ? 'Checked on this device by the anomaly model only. It can tell something is unusual, not what the defect is.'
      : 'Checked on this device by the anomaly model only; nothing unusual found.'
  return (
    <p className="muted small">
      {tr(text)}
      {a && ` ${tr('Anomaly score {x}% of its threshold.', { x: Math.round((a.ratio ?? a.score / a.threshold) * 100) })}`}
    </p>
  )
}

const TYPES = Object.keys(DEFECT_LABELS)
const pctOrNull = (v: number | null) => (v == null ? null : v * 100)

/** "Is this right?" Every answer becomes a label that scores Gemini and the model. */
export function ReviewBar({ inspection, onDone }: { inspection: Inspection; onDone: (i: Inspection) => void }) {
  const tr = useTr()
  const [mode, setMode] = useState<'ask' | 'fix'>('ask')
  const [truth, setTruth] = useState<'pass' | 'fail'>(inspection.result === 'pass' ? 'fail' : 'pass')
  const [kind, setKind] = useState('stain')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (inspection.review) {
    const r = inspection.review
    return (
      <p className="muted small">{tr('Reviewed: {x}{x2}.', { x: r.agreed ? tr('the inspector agreed') : r.true_result === 'pass' ? tr('corrected to pass') : tr('corrected to fail'), x2: r.true_defects.length ? ` (${r.true_defects.map((d) => tr(DEFECT_LABELS[d as keyof typeof DEFECT_LABELS] ?? d)).join(', ')})` : '' })}</p>
    )
  }
  async function send(body: Parameters<typeof reviewInspection>[1]) {
    setBusy(true)
    setError(null)
    try {
      onDone(await reviewInspection(inspection.id, body))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const canAgree = inspection.result !== 'check_by_hand'
  return (
    <div className="review-bar">
      {mode === 'ask' ? (
        <div className="row">
          <span className="small">{tr('Is this right?')}</span>
          {canAgree && (
            <button type="button" className="btn btn-small" disabled={busy} onClick={() => send({ agree: true })}>{tr('Yes')}</button>
          )}
          <button type="button" className="btn btn-small" disabled={busy} onClick={() => setMode('fix')}>
            {canAgree ? tr('No, correct it') : tr('Record what it is')}
          </button>
        </div>
      ) : (
        <div className="row">
          <select value={truth} onChange={(e) => setTruth(e.target.value as 'pass' | 'fail')} aria-label={tr('The piece really')}>
            <option value="pass">{tr('It passes')}</option>
            <option value="fail">{tr('It fails')}</option>
          </select>
          {truth === 'fail' && (
            <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label={tr('Defect')}>
              {TYPES.map((t) => (
                <option key={t} value={t}>
                  {tr(DEFECT_LABELS[t as keyof typeof DEFECT_LABELS])}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            className="btn btn-small btn-primary"
            disabled={busy}
            onClick={() => send({ agree: false, true_result: truth, true_defects: truth === 'fail' ? [kind] : [] })}
          >{tr('Save')}</button>
          <button type="button" className="link-btn small" onClick={() => setMode('ask')}>{tr('Cancel')}</button>
        </div>
      )}
      <ErrorNote error={error} />
    </div>
  )
}

/** Keep checking with the anomaly model when the network is down; send the results later. */
export function OfflineCard({
  styleId,
  offline,
  setOffline,
  model,
  setModel,
}: {
  styleId: string
  offline: boolean
  setOffline: (v: boolean) => void
  model: AnomalyModel | null
  setModel: (m: AnomalyModel | null) => void
}) {
  const tr = useTr()
  const [waiting, setWaiting] = useState(queued().length)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const tick = () => setWaiting(queued().length)
    const id = window.setInterval(tick, 2000)
    return () => window.clearInterval(id)
  }, [])

  async function download() {
    setBusy(true)
    setError(null)
    try {
      const m = await downloadModel(styleId)
      setModel(m)
      setMsg(tr('Saved the {styleId} model on this device ({bank_rows} normal patches, trained on {trained_on} photos).', { styleId, bank_rows: m.bank_rows, trained_on: m.trained_on }))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  async function send() {
    setBusy(true)
    setError(null)
    try {
      const n = await flushQueue()
      setWaiting(0)
      setMsg(n === 1 ? tr('Sent 1 result.') : tr('Sent {n} results.', { n }))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title={tr('Offline checking')} aside={offline ? <Pill tone="check">{tr('Offline')}</Pill> : <Pill tone="pass">{tr('Online')}</Pill>}>
      <p className="card-sub">{tr('The anomaly model runs on this device, so pieces can still be screened when the WiFi drops. It flags anything unusual; it cannot name the defect, so flagged pieces are saved as "check by hand".')}</p>
      <div className="row">
        <button type="button" className="btn" disabled={busy || offline} onClick={download}>
          {model ? tr('Update the saved model') : tr('Save the {styleId} model on this device', { styleId })}
        </button>
        <label className="row small">
          <input type="checkbox" checked={offline} disabled={!model} onChange={(e) => setOffline(e.target.checked)} />{tr('Check without the network')}</label>
        {waiting > 0 && (
          <button type="button" className="btn btn-primary" disabled={busy || !navigator.onLine} onClick={send}>{waiting === 1 ? tr('Send 1 saved result') : tr('Send {n} saved results', { n: waiting })}</button>
        )}
        {busy && <Spinner label={tr('Working')} />}
      </div>
      {!model && <p className="muted small">{tr('No model saved on this device for {styleId} yet.', { styleId })}</p>}
      {msg && <p className="muted small">{msg}</p>}
      <ErrorNote error={error} />
    </Card>
  )
}

/** Train the model, and compare it with Gemini on what inspectors confirmed. */
export function ModelCard({ styleId, canTrain }: { styleId: string; canTrain: boolean }) {
  const tr = useTr()
  const [models, setModels] = useState<AnomalySummary[]>([])
  const [scores, setScores] = useState<QualityScores | null>(null)
  const [photos, setPhotos] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    listModels()
      .then(setModels)
      .catch(() => setModels([]))
    getScores(styleId)
      .then(setScores)
      .catch(() => setScores(null))
  }, [styleId])
  useEffect(load, [load])

  async function train() {
    setBusy(true)
    setError(null)
    try {
      await trainModel(styleId, photos)
      setPhotos([])
      load()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const mine = models.find((m) => m.style_id === styleId)
  const kinds = Object.keys(scores?.by_defect ?? {})
  const pct = (v: number | null | undefined) => (v == null ? '—' : formatPct(v * 100))
  return (
    <ChartCard
      title={tr('Gemini and the anomaly model, measured')}
      subtitle={tr('On pieces the inspectors confirmed or corrected ({x} so far). Each defect type uses whichever catches more.', { x: scores?.labelled ?? 0 })}
      table={{
        head: [tr('Defect'), tr('Pieces'), tr('Gemini caught'), tr('Model caught'), tr('Uses')],
        rows: kinds.map((k) => {
          const r = scores!.by_defect[k]
          return [
            tr(DEFECT_LABELS[k as keyof typeof DEFECT_LABELS] ?? k),
            Math.max(r.gemini.pieces, r.anomaly.pieces),
            pct(r.gemini.recall),
            pct(r.anomaly.recall),
            r.use === 'anomaly' ? 'Anomaly model' : 'Gemini',
          ]
        }),
      }}
    >
      <div className="stats">
        <Stat label={tr('Gemini: defects caught')} value={pct(scores?.gemini.recall)} hint={tr('precision {x}', { x: pct(scores?.gemini.precision) })} />
        <Stat label={tr('Model: defects caught')} value={pct(scores?.anomaly.recall)} hint={tr('precision {x}', { x: pct(scores?.anomaly.precision) })} />
        <Stat
          label={tr('Model passes pieces alone')}
          value={scores?.skip_gemini_when_normal ? tr('Yes') : tr('Not yet')}
          hint={scores?.skip_gemini_when_normal ? tr('Gemini only sees flagged pieces') : tr('needs 95% of 20+ confirmed defects')}
        />
      </div>
      {kinds.length > 0 ? (
        <ColumnChart
          labels={kinds.map((k) => tr(DEFECT_LABELS[k as keyof typeof DEFECT_LABELS] ?? k))}
          series={[
            { id: 'gemini', name: 'Gemini', color: 'var(--series-1)', values: kinds.map((k) => pctOrNull(scores!.by_defect[k].gemini.recall)) },
            { id: 'anomaly', name: tr('Anomaly model'), color: 'var(--series-2)', values: kinds.map((k) => pctOrNull(scores!.by_defect[k].anomaly.recall)) },
          ]}
          height={170}
          unit="%"
          yMax={100}
        />
      ) : (
        <div className="chart-empty" style={{ height: 120 }}>{tr('No reviewed pieces yet. Answer "Is this right?" after each check to build the comparison.')}</div>
      )}
      <div className="section-title">{tr('Model for {styleId}', { styleId })}</div>
      {mine ? (
        <p className="small">{tr('Trained on {trained_on} photos of good pieces{x}; {bank_rows} normal patches; threshold {threshold}.', { trained_on: mine.trained_on, x: mine.trained_at ? ` ${tr('on {x}', { x: mine.trained_at.slice(0, 10) })}` : '', bank_rows: mine.bank_rows, threshold: mine.threshold })}</p>
      ) : (
        <p className="muted small">{tr('No anomaly model yet: every piece goes to Gemini.')}</p>
      )}
      {canTrain && (
        <div className="inline-form">
          <div className="file-field">
            <span className="field-label">{tr('Photos of good pieces')}</span>
            <DropZone accept="image/*" multiple hint={tr('50+ in the same view and light')} files={photos} onFiles={setPhotos} />
          </div>
          <button type="button" className="btn btn-primary" disabled={busy || photos.length < 5} onClick={train}>
            {busy ? tr('Training…') : photos.length === 1 ? tr('Train on 1 photo') : tr('Train on {n} photos', { n: photos.length })}
          </button>
        </div>
      )}
      <ErrorNote error={error} />
    </ChartCard>
  )
}

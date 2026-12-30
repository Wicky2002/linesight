import { useTr } from '../i18n'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { errorMessage, type Source } from '../api/client'
import { Card, ErrorNote, FileField, PageHeader, Pill, SourceBadge, Spinner, Stat } from '../components/ui'
import { VoiceReview } from '../components/VoiceReview'
import { ColumnChart } from '../components/charts'
import { getStyleOperations, type Operation } from '../modules/linePlanning'
import { runTimeStudy, updateTimeStudy, type TimeStudy } from '../modules/timeStudy'
import { LineSelect, StyleSelect } from '../components/pickers'

const FPS_OPTIONS = [1, 2, 5]

export function TimeStudyPage() {
  const tr = useTr()
  const [video, setVideo] = useState<File | null>(null)
  const [styleId, setStyleId] = useState('ST-1042')
  const [ops, setOps] = useState<Operation[]>([])
  const [operationId, setOperationId] = useState('op-08')
  const [lineId, setLineId] = useState('L1')
  const [fps, setFps] = useState(2)
  const [ratingPct, setRatingPct] = useState(100)
  const [allowancePct, setAllowancePct] = useState(15)

  const [study, setStudy] = useState<TimeStudy | null>(null)
  const [source, setSource] = useState<Source | null>(null)
  const [busy, setBusy] = useState(false)
  const [updating, setUpdating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Voice changes arrive between renders: always build on the latest saved study.
  const studyRef = useRef<TimeStudy | null>(null)
  useEffect(() => {
    studyRef.current = study
  }, [study])

  useEffect(() => {
    let live = true
    getStyleOperations(styleId)
      .then((r) => live && setOps(r.data))
      .catch(() => live && setOps([]))
    return () => {
      live = false
    }
  }, [styleId])

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!video) return
    setBusy(true)
    setError(null)
    setStudy(null)
    try {
      const r = await runTimeStudy({ video, styleId, operationId, lineId, fps, rating: ratingPct / 100, allowance: allowancePct / 100 })
      setStudy(r.data)
      setSource(r.source)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function update(changes: { excluded?: number[]; rating?: number; allowance?: number }): Promise<TimeStudy | null> {
    const current = studyRef.current
    if (!current) return null
    setUpdating(true)
    setError(null)
    try {
      const r = await updateTimeStudy(current, {
        excluded: changes.excluded ?? current.cycles.filter((c) => c.excluded).map((c) => c.index),
        rating: changes.rating ?? current.rating,
        allowance: changes.allowance ?? current.allowance,
      })
      studyRef.current = r.data
      setStudy(r.data)
      return r.data
    } catch (err) {
      setError(errorMessage(err))
      return null
    } finally {
      setUpdating(false)
    }
  }

  function toggle(index: number) {
    if (!study) return
    const excluded = new Set(study.cycles.filter((c) => c.excluded).map((c) => c.index))
    if (excluded.has(index)) excluded.delete(index)
    else excluded.add(index)
    void update({ excluded: [...excluded].sort((a, b) => a - b) })
  }

  const kept = study ? study.cycles.filter((c) => !c.excluded) : []
  const flagged = study ? study.cycles.filter((c) => c.flag) : []
  const opName = (id: string) => ops.find((o) => o.id === id)?.name ?? id
  const currentSmv = study ? ops.find((o) => o.id === study.operation_id)?.smv : undefined

  return (
    <>
      <PageHeader title={tr('Time study')} subtitle={tr('Film one operation for 1–2 minutes. Gemini times every cycle and works out the SMV.')} />

      <div className="grid grid-2">
        <Card title={tr('1. Video')}>
          <form className="form" onSubmit={submit}>
            <FileField label={tr('Video of one operation (no faces)')} accept="video/*" file={video} onChange={setVideo} />
            <div className="form-row">
              <label>
                <span className="field-label">{tr('Style')}</span>
                <StyleSelect value={styleId} onChange={setStyleId} />
              </label>
              <label>
                <span className="field-label">{tr('Operation')}</span>
                <select value={operationId} onChange={(e) => setOperationId(e.target.value)}>
                  {ops.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.sequence}. {o.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span className="field-label">{tr('Line')}</span>
                <LineSelect value={lineId} onChange={setLineId} />
              </label>
            </div>
            <div className="form-row">
              <label>
                <span className="field-label">{tr('Frames per second')}</span>
                <select value={fps} onChange={(e) => setFps(Number(e.target.value))}>
                  {FPS_OPTIONS.map((f) => (
                    <option key={f} value={f}>
                      {f} fps{f === 2 ? ` ${tr('(default)')}` : ''}
                    </option>
                  ))}
                </select>
                <span className="field-hint">{tr('Higher is more precise but slower.')}</span>
              </label>
              <label>
                <span className="field-label">{tr('Rating %')}</span>
                <input type="number" min={50} max={150} value={ratingPct} onChange={(e) => setRatingPct(Number(e.target.value))} />
              </label>
              <label>
                <span className="field-label">{tr('Allowances %')}</span>
                <input type="number" min={0} max={50} value={allowancePct} onChange={(e) => setAllowancePct(Number(e.target.value))} />
              </label>
            </div>
            <div className="row">
              <button className="btn btn-primary" disabled={!video || busy}>
                {busy ? tr('Timing…') : tr('Time this video')}
              </button>
              {busy && <Spinner label={tr('Gemini is watching the video')} />}
            </div>
            <ErrorNote error={error} />
          </form>
        </Card>

        <Card title={tr('2. Result')} aside={<SourceBadge source={source} />}>
          {!study && <p className="empty">{tr('Upload a video to see each cycle and the SMV.')}</p>}
          {study && (
            <>
              {study.check_by_hand && <p className="notice">{tr("Gemini wasn't sure about this video. Check the cycles by hand before using the SMV.")}</p>}
              <div className="stats">
                <Stat
                  label="SMV"
                  value={`${study.smv.toFixed(2)} min`}
                  hint={currentSmv !== undefined ? tr('{x} · was {x2}', { x: opName(study.operation_id), x2: currentSmv.toFixed(2) }) : opName(study.operation_id)}
                />
                <Stat label={tr('Cycles used')} value={`${kept.length} / ${study.cycles.length}`} hint={tr('median {x} s', { x: study.median_cycle_s.toFixed(1) })} />
                <Stat label={tr('Observed time')} value={`${(study.observed_min * 60).toFixed(2)} s`} hint={`${study.observed_min.toFixed(3)} min`} />
                <Stat label={tr('Unusual cycles')} value={flagged.length} tone={flagged.length ? 'check' : undefined} hint={tr('{x}% confidence', { x: Math.round(study.confidence * 100) })} />
              </div>
              <div className="row">
                <label className="row small">{tr('Rating %')}<input
                    type="number"
                    style={{ width: 80 }}
                    value={Math.round(study.rating * 100)}
                    disabled={updating}
                    onChange={(e) => void update({ rating: Number(e.target.value) / 100 })}
                  />
                </label>
                <label className="row small">{tr('Allowances %')}<input
                    type="number"
                    style={{ width: 80 }}
                    value={Math.round(study.allowance * 100)}
                    disabled={updating}
                    onChange={(e) => void update({ allowance: Number(e.target.value) / 100 })}
                  />
                </label>
                {updating && <Spinner label={tr('Recalculating')} />}
              </div>
              {source === 'api' && <VoiceReview study={study} apply={update} />}
              {study.notes && <p className="explain">{study.notes}</p>}
            </>
          )}
        </Card>
      </div>

      {study && (
        <Card title={tr('Cycles')} aside={<Link to="/line-planning">{tr('Use in line planning →')}</Link>}>
          <p className="card-sub">{tr("Each cycle's time against the median · unusual cycles in red, ignored ones left out")}</p>
          <ColumnChart
            labels={study.cycles.map((c) => `#${c.index}`)}
            fullLabels={study.cycles.map((c) => `${tr('Cycle {n}', { n: c.index })}${c.flag ? ` (${c.flag === 'slow' ? tr('slow') : tr('fast')})` : ''}${c.excluded ? ` ${tr('· ignored')}` : ''}`)}
            series={[{ id: 'cycle', name: tr('Cycle time'), color: 'var(--series-1)', values: study.cycles.map((c) => (c.excluded ? null : c.duration_s)) }]}
            height={160}
            unit=" s"
            refLine={{ value: Math.round(study.median_cycle_s * 10) / 10, label: tr('Median {x} s', { x: study.median_cycle_s.toFixed(1) }) }}
            highlight={(_, i) => Boolean(study.cycles[i].flag)}
          />
          <div className="table-wrap" style={{ marginTop: '0.75rem' }}>
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th className="num">{tr('Start')}</th>
                  <th className="num">{tr('End')}</th>
                  <th className="num">{tr('Time')}</th>
                  <th>{tr('Work elements')}</th>
                  <th>{tr('Flag')}</th>
                  <th>{tr('Use')}</th>
                </tr>
              </thead>
              <tbody>
                {study.cycles.map((c) => (
                  <tr key={c.index} className={c.excluded ? 'row-excluded' : c.flag ? 'row-flagged' : ''}>
                    <td>{c.index}</td>
                    <td className="num">{c.start_s.toFixed(1)} s</td>
                    <td className="num">{c.end_s.toFixed(1)} s</td>
                    <td className="num">
                      <strong>{c.duration_s.toFixed(1)} s</strong>
                    </td>
                    <td className="small">{c.elements.map((el) => `${el.name} ${el.duration_s.toFixed(1)}`).join(' · ')}</td>
                    <td>
                      {c.flag && (
                        <span title={c.flag_reason ?? undefined}>
                          <Pill tone="check">{c.flag === 'slow' ? tr('Slow') : tr('Fast')}</Pill>
                        </span>
                      )}
                    </td>
                    <td>
                      <button className="btn btn-sm" disabled={updating} onClick={() => toggle(c.index)}>
                        {c.excluded ? tr('Include') : tr('Ignore')}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">{tr("Unusual = more than 25% away from the median cycle. Ignored cycles don't count towards the SMV.")}</p>
        </Card>
      )}
    </>
  )
}

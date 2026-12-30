/** Hands-free inspection card: Gemini Live, or the browser's own dictation / typing as a fallback. */
import { dateLocale, useTr } from '../i18n'
import { useEffect, useRef, useState } from 'react'
import { errorMessage } from '../api/client'
import { Card, ErrorNote } from './ui'
import { LiveVoice } from './LiveVoice'
import { describe, fromCall, INSPECT_TOOLS, inspectInstruction, parseSpoken, recordSpoken } from '../modules/inspectorVoice'
import type { Operation } from '../modules/styles'
import { useLineName } from './useCatalog'

type Recognition = { lang: string; interimResults: boolean; onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void; onend: () => void; start: () => void }

function speechRecognition(): (new () => Recognition) | null {
  const w = window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

export function InspectorVoice({ styleId, lineId, ops, onSaved }: { styleId: string; lineId: string; ops: Operation[]; onSaved: () => void }) {
  const tr = useTr()
  const lineName = useLineName()
  const [text, setText] = useState('')
  const [log, setLog] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [hearing, setHearing] = useState(false)
  const ctx = useRef({ styleId, lineId, ops })
  useEffect(() => {
    ctx.current = { styleId, lineId, ops }
  }, [styleId, lineId, ops])

  async function save(said: string, source: 'voice' | 'manual') {
    setError(null)
    const spoken = parseSpoken(said, ops)
    try {
      const ins = await recordSpoken({ styleId, lineId, spoken, source, note: said })
      setLog((l) => [`${new Date().toLocaleTimeString(dateLocale(), { hour: '2-digit', minute: '2-digit' })} · ${describe(spoken)} → ${ins.result}`, ...l].slice(0, 6))
      setText('')
      onSaved()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  function dictate() {
    const Rec = speechRecognition()
    if (!Rec) return
    const rec = new Rec()
    rec.lang = 'en-US'
    rec.interimResults = false
    rec.onresult = (e) => void save(e.results[0][0].transcript, 'voice')
    rec.onend = () => setHearing(false)
    setHearing(true)
    rec.start()
  }

  return (
    <Card title={tr('Hands-free inspection')}>
      <p className="card-sub">{tr('Hold the garment and say the result: "pass", or "minor stain, left pocket". Each one is saved for {x}.', { x: lineName(lineId) })}</p>
      <LiveVoice
        tokenPath="/quality/live-token"
        instruction={() => inspectInstruction(ctx.current.ops)}
        tools={INSPECT_TOOLS}
        label={tr('Inspect by voice (Gemini Live)')}
        greeting={tr('Listening. Say "pass" or name the defect.')}
        onCall={async (name, args) => {
          const spoken = fromCall(name, args, ctx.current.ops)
          if (spoken.result === 'unknown') return { ok: false, text: spoken.reason }
          const ins = await recordSpoken({ styleId: ctx.current.styleId, lineId: ctx.current.lineId, spoken, source: 'voice' })
          onSaved()
          return { ok: true, text: `${describe(spoken)}: saved as ${ins.result}.` }
        }}
      />
      <form
        className="inline-form"
        onSubmit={(e) => {
          e.preventDefault()
          if (text.trim()) void save(text, 'manual')
        }}
      >
        <label>
          <span className="field-label">{tr("Or say it with this device's dictation, or type it")}</span>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder={tr('minor stain, left pocket')} />
        </label>
        {speechRecognition() && (
          <button type="button" className="btn" onClick={dictate} disabled={hearing}>
            {hearing ? tr('Listening…') : tr('Dictate')}
          </button>
        )}
        <button className="btn btn-primary" disabled={!text.trim()}>{tr('Save')}</button>
      </form>
      {text.trim() && <p className="muted small">{tr('Will save: {x}', { x: describe(parseSpoken(text, ops)) })}</p>}
      {log.length > 0 && (
        <ul className="voice-log small">
          {log.map((l, i) => (
            <li key={i}>{l}</li>
          ))}
        </ul>
      )}
      <ErrorNote error={error} />
    </Card>
  )
}

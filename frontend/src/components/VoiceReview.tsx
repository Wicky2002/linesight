/**
 * Mic button for voice review of a time study (#24), using the Gemini Live API.
 * The backend hands out a one-use token (POST /time-study/live-token); the API key never reaches the browser.
 * Gemini proposes function calls; applyVoiceCall checks each one before the study is saved.
 */
import { useEffect, useRef, useState } from 'react'
import { apiFetch, errorMessage } from '../api/client'
import type { TimeStudy } from '../modules/timeStudy'
import { applyVoiceCall, systemInstruction, VOICE_TOOLS, type StudyChanges } from '../modules/voiceReview'

type Line = { who: 'you' | 'gemini' | 'done' | 'error'; text: string }
type Props = { study: TimeStudy; apply: (changes: StudyChanges) => Promise<TimeStudy | null> }

// Mic frames → main thread. Inline so no extra file has to be served.
const WORKLET = `class Capture extends AudioWorkletProcessor {
  process(inputs) { const ch = inputs[0] && inputs[0][0]; if (ch) this.port.postMessage(ch.slice(0)); return true }
}
registerProcessor('linesight-capture', Capture)`

function toBase64Pcm16(samples: Float32Array): string {
  const pcm = new Int16Array(samples.length)
  for (let i = 0; i < samples.length; i++) pcm[i] = Math.max(-1, Math.min(1, samples[i])) * 0x7fff
  let bin = ''
  const bytes = new Uint8Array(pcm.buffer)
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i])
  return btoa(bin)
}

function fromBase64Pcm16(data: string): Float32Array {
  const bin = atob(data)
  const pcm = new Int16Array(bin.length / 2)
  for (let i = 0; i < pcm.length; i++) pcm[i] = (bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8)) << 16 >> 16
  return Float32Array.from(pcm, (v) => v / 0x8000)
}

export function VoiceReview({ study, apply }: Props) {
  const [state, setState] = useState<'off' | 'starting' | 'listening'>('off')
  const [log, setLog] = useState<Line[]>([])
  const studyRef = useRef(study)
  const stopRef = useRef<(() => void) | null>(null)

  useEffect(() => {
    studyRef.current = study
  }, [study])
  useEffect(() => () => stopRef.current?.(), [])

  const add = (line: Line) => setLog((l) => [...l.slice(-7), line])

  async function start() {
    setState('starting')
    setLog([])
    const cleanup: (() => void)[] = []
    const stop = () => {
      cleanup.splice(0).reverse().forEach((f) => f())
      stopRef.current = null
      setState('off')
    }
    stopRef.current = stop
    try {
      const { token, model } = await apiFetch<{ token: string; model: string }>('/time-study/live-token', { method: 'POST' })
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      cleanup.push(() => stream.getTracks().forEach((t) => t.stop()))

      const { GoogleGenAI, Modality } = await import('@google/genai')
      const ai = new GoogleGenAI({ apiKey: token, httpOptions: { apiVersion: 'v1alpha' } })

      // Gemini's spoken reply: 24 kHz PCM, played back in order.
      const speaker = new AudioContext({ sampleRate: 24000 })
      cleanup.push(() => void speaker.close())
      let playAt = 0
      let heard = ''
      let said = ''

      const session = await ai.live.connect({
        model,
        config: {
          responseModalities: [Modality.AUDIO],
          systemInstruction: systemInstruction(studyRef.current),
          tools: VOICE_TOOLS as never,
          inputAudioTranscription: {},
          outputAudioTranscription: {},
        },
        callbacks: {
          onmessage: (msg) => {
            const content = msg.serverContent
            if (content?.inputTranscription?.text) heard += content.inputTranscription.text
            if (content?.outputTranscription?.text) said += content.outputTranscription.text
            for (const part of content?.modelTurn?.parts ?? []) {
              const data = part.inlineData?.data
              if (!data) continue
              const samples = fromBase64Pcm16(data)
              const buf = speaker.createBuffer(1, samples.length, 24000)
              buf.copyToChannel(samples as Float32Array<ArrayBuffer>, 0)
              const src = speaker.createBufferSource()
              src.buffer = buf
              src.connect(speaker.destination)
              playAt = Math.max(playAt, speaker.currentTime)
              src.start(playAt)
              playAt += buf.duration
            }
            if (content?.turnComplete) {
              if (heard.trim()) add({ who: 'you', text: heard.trim() })
              if (said.trim()) add({ who: 'gemini', text: said.trim() })
              heard = ''
              said = ''
            }
            const calls = msg.toolCall?.functionCalls ?? []
            if (calls.length) void handleCalls(calls)
          },
          onerror: (e) => add({ who: 'error', text: e.message || 'Live connection error' }),
          onclose: (e) => {
            if (e.reason) add({ who: 'error', text: `Session ended: ${e.reason}` })
            stop()
          },
        },
      })
      cleanup.push(() => session.close())

      async function handleCalls(calls: { id?: string; name?: string; args?: Record<string, unknown> }[]) {
        if (heard.trim()) add({ who: 'you', text: heard.trim() })
        heard = ''
        const functionResponses = []
        for (const call of calls) {
          const outcome = applyVoiceCall(studyRef.current, call.name, call.args)
          let result = outcome.reply
          if (outcome.changes) {
            const updated = await apply(outcome.changes)
            if (updated) {
              studyRef.current = updated
              result = `${outcome.reply} New SMV ${updated.smv.toFixed(2)} min.`
              add({ who: 'done', text: result })
            } else {
              result = 'Saving the change failed.'
              add({ who: 'error', text: result })
            }
          } else {
            add({ who: 'error', text: outcome.reply })
          }
          functionResponses.push({ id: call.id, name: call.name, response: { result } })
        }
        session.sendToolResponse({ functionResponses })
      }

      // Mic → 16 kHz PCM → Gemini, in ~100 ms chunks.
      const mic = new AudioContext({ sampleRate: 16000 })
      cleanup.push(() => void mic.close())
      const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
      await mic.audioWorklet.addModule(url)
      URL.revokeObjectURL(url)
      const node = new AudioWorkletNode(mic, 'linesight-capture')
      let pending: Float32Array[] = []
      let size = 0
      node.port.onmessage = (e: MessageEvent<Float32Array>) => {
        pending.push(e.data)
        size += e.data.length
        if (size < 1600) return
        const chunk = new Float32Array(size)
        let at = 0
        for (const p of pending) {
          chunk.set(p, at)
          at += p.length
        }
        pending = []
        size = 0
        session.sendRealtimeInput({ audio: { data: toBase64Pcm16(chunk), mimeType: 'audio/pcm;rate=16000' } })
      }
      mic.createMediaStreamSource(stream).connect(node)
      setState('listening')
      add({ who: 'gemini', text: 'Listening. Try "ignore cycle 3" or "set the rating to 95".' })
    } catch (err) {
      add({ who: 'error', text: errorMessage(err) })
      stop()
    }
  }

  return (
    <div className="voice-review">
      <div className="row">
        {state === 'off' ? (
          <button type="button" className="btn btn-sm" onClick={() => void start()} title="Change the study by voice (Gemini Live)">
            🎤 Review by voice
          </button>
        ) : (
          <button type="button" className="btn btn-sm btn-primary" onClick={() => stopRef.current?.()} disabled={state === 'starting'}>
            {state === 'starting' ? 'Connecting…' : '■ Stop listening'}
          </button>
        )}
        {state === 'listening' && <span className="small muted">Gemini Live is listening</span>}
      </div>
      {log.length > 0 && (
        <ul className="voice-log small">
          {log.map((l, i) => (
            <li key={i} className={`voice-${l.who}`}>
              <strong>{l.who === 'you' ? 'You' : l.who === 'done' ? 'Changed' : l.who === 'error' ? 'Not changed' : 'Gemini'}:</strong> {l.text}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

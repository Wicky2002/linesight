/**
 * Voice review of a time study (#24): what Gemini Live may change, and how a call becomes a change.
 * Gemini only proposes a function call; this file checks it against the study before anything is saved.
 */
import type { TimeStudy } from './timeStudy'

export type StudyChanges = { excluded?: number[]; rating?: number; allowance?: number }
export type VoiceOutcome = { changes: StudyChanges | null; reply: string }

const RATING = [50, 150] as const
const ALLOWANCE = [0, 100] as const

/** Function declarations for the Live session (Gemini API schema, OpenAPI subset). */
export const VOICE_TOOLS = [
  {
    functionDeclarations: [
      {
        name: 'exclude_cycle',
        description: 'Leave one cycle out of the SMV, e.g. "ignore cycle 3".',
        parameters: {
          type: 'OBJECT',
          properties: { index: { type: 'INTEGER', description: 'Cycle number as shown, starting at 1' } },
          required: ['index'],
        },
      },
      {
        name: 'include_cycle',
        description: 'Put a cycle that was left out back into the SMV.',
        parameters: { type: 'OBJECT', properties: { index: { type: 'INTEGER' } }, required: ['index'] },
      },
      {
        name: 'set_rating',
        description: 'Set the performance rating in percent, e.g. "rating 95".',
        parameters: {
          type: 'OBJECT',
          properties: { percent: { type: 'NUMBER', description: `${RATING[0]} to ${RATING[1]}` } },
          required: ['percent'],
        },
      },
      {
        name: 'set_allowance',
        description: 'Set the allowances in percent, e.g. "allowance 18 percent".',
        parameters: {
          type: 'OBJECT',
          properties: { percent: { type: 'NUMBER', description: `${ALLOWANCE[0]} to ${ALLOWANCE[1]}` } },
          required: ['percent'],
        },
      },
    ],
  },
]

export function systemInstruction(study: TimeStudy): string {
  const cycles = study.cycles
    .map((c) => `${c.index}: ${c.duration_s.toFixed(1)} s${c.flag ? ` (${c.flag})` : ''}${c.excluded ? ' [left out]' : ''}`)
    .join('; ')
  return [
    'You help an industrial engineer review a garment-factory time study by voice.',
    'Only change the study with the functions given. One function call per instruction.',
    'If the request is unclear or not about this study, ask a short question instead of guessing.',
    `Operation: ${study.operation ?? study.operation_id}. Cycles: ${cycles}.`,
    `Rating ${Math.round(study.rating * 100)}%, allowances ${Math.round(study.allowance * 100)}%, SMV ${study.smv.toFixed(2)} min.`,
    'After a change, say the new SMV in one short sentence.',
  ].join('\n')
}

const excludedOf = (s: TimeStudy) => s.cycles.filter((c) => c.excluded).map((c) => c.index)

function num(v: unknown): number | null {
  const n = typeof v === 'string' ? Number(v) : v
  return typeof n === 'number' && Number.isFinite(n) ? n : null
}

/** Check one function call from Gemini against the study; return the change to save, or why not. */
export function applyVoiceCall(study: TimeStudy, name: string | undefined, args: Record<string, unknown> | undefined): VoiceOutcome {
  const a = args ?? {}
  const known = new Set(study.cycles.map((c) => c.index))
  const excluded = new Set(excludedOf(study))

  if (name === 'exclude_cycle' || name === 'include_cycle') {
    const i = num(a.index)
    if (i === null || !known.has(i)) return { changes: null, reply: `There is no cycle ${a.index ?? '?'}. Cycles are 1 to ${study.cycles.length}.` }
    if (name === 'exclude_cycle') {
      if (excluded.has(i)) return { changes: null, reply: `Cycle ${i} is already left out.` }
      if (excluded.size + 1 >= known.size) return { changes: null, reply: 'At least one cycle has to stay in.' }
      excluded.add(i)
    } else {
      if (!excluded.has(i)) return { changes: null, reply: `Cycle ${i} is already in.` }
      excluded.delete(i)
    }
    return { changes: { excluded: [...excluded].sort((x, y) => x - y) }, reply: `${name === 'exclude_cycle' ? 'Left out' : 'Put back'} cycle ${i}.` }
  }

  if (name === 'set_rating' || name === 'set_allowance') {
    const p = num(a.percent)
    const [lo, hi] = name === 'set_rating' ? RATING : ALLOWANCE
    const what = name === 'set_rating' ? 'Rating' : 'Allowance'
    if (p === null || p < lo || p > hi) return { changes: null, reply: `${what} must be between ${lo} and ${hi} percent.` }
    const value = Math.round(p) / 100
    return { changes: name === 'set_rating' ? { rating: value } : { allowance: value }, reply: `${what} set to ${Math.round(p)}%.` }
  }

  return { changes: null, reply: `I can't do "${name ?? 'that'}" here.` }
}

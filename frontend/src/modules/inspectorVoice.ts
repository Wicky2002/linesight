/**
 * Hands-free inspection: the inspector holds the garment and says "minor stain, left pocket".
 * With Gemini Live, Gemini turns speech into a record_defect / record_pass call. Without it (no key,
 * no network to Gemini), the browser's own speech recognition or typing goes through parseSpoken().
 */
import { apiFetch, json } from '../api/client'
import { DEFECT_LABELS, normalizeInspection, type DefectType, type Inspection } from './quality'
import type { Operation } from './styles'

export type SpokenDefect = { type: DefectType; severity: 'minor' | 'major' | 'critical'; location: string; likely_operation_id: string | null }
export type Spoken = { result: 'pass' } | { result: 'fail'; defect: SpokenDefect } | { result: 'unknown'; reason: string }

const TYPE_WORDS: [DefectType, RegExp][] = [
  ['stain', /\b(stain|spot|mark|oil|dirt|dirty)\b/],
  ['skipped_stitches', /\b(skip|skipped|broken stitch|missing stitch|stitch(es)? (missing|broken|skipped)|skip stitch)\b/],
  ['wrinkled_seam', /\b(pucker|puckering|wrinkle|wrinkled|wavy|gathered)\b/],
  ['crooked_pocket', /\b(crooked|not straight|uneven|misaligned|off centre|off center)\b/],
  ['loose_threads', /\b(thread|threads|loose end|tail)\b/],
]
const PASS = /^(pass|passed|good|ok|okay|fine|clean|no defects?)\b/
// Words that are not part of where the defect is: verdicts, severity, the defect's own nouns.
const FILLER =
  /\b(fail|failed|failing|reject|rejected|defect|defects|it|has|have|there|is|are|a|an|the|on|at|in|near|by|minor|major|critical|small|slight|stitch|stitches|stitching)\b/g
const GENERIC = new Set(['attach', 'set', 'join', 'seam', 'the', 'and', 'of'])

export function parseSpoken(text: string, ops: Operation[]): Spoken {
  const t = text
    .toLowerCase()
    .replace(/[.,!?]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  if (!t) return { result: 'unknown', reason: 'Nothing heard.' }
  if (PASS.test(t)) return { result: 'pass' }
  const found = TYPE_WORDS.find(([, re]) => re.test(t))
  if (!found) return { result: 'unknown', reason: `Didn't catch a defect in "${text}". Try "minor stain, left pocket".` }
  const type = found[0]
  const severity = /\bcritical\b/.test(t) ? 'critical' : /\bminor\b|\bsmall\b|\bslight\b/.test(t) ? 'minor' : 'major'
  const location = t.replace(new RegExp(found[1].source, 'g'), ' ').replace(FILLER, ' ').replace(/\s+/g, ' ').trim()
  const words = new Set(location.split(' '))
  // The step whose name shares a specific word with the location: "collar" -> Collar attach.
  const op = ops.find((o) =>
    o.name
      .toLowerCase()
      .split(/\s+/)
      .some((w) => !GENERIC.has(w) && (words.has(w) || words.has(`${w}s`))),
  )
  return { result: 'fail', defect: { type, severity, location, likely_operation_id: op?.id ?? null } }
}

export function describe(s: Spoken): string {
  if (s.result === 'pass') return 'Pass'
  if (s.result === 'unknown') return s.reason
  const d = s.defect
  return `${d.severity} ${DEFECT_LABELS[d.type].toLowerCase()}${d.location ? `, ${d.location}` : ''}`
}

export function recordSpoken(input: { styleId: string; lineId: string; spoken: Spoken; source: 'voice' | 'manual'; note?: string }): Promise<Inspection> {
  const s = input.spoken
  if (s.result === 'unknown') return Promise.reject(new Error(s.reason))
  return apiFetch<Inspection>(
    '/quality/manual',
    json({ style_id: input.styleId, line_id: input.lineId, result: s.result, defects: s.result === 'fail' ? [s.defect] : [], note: input.note ?? '', source: input.source }),
  ).then(normalizeInspection)
}

/** Gemini Live function declarations for inspection. */
export const INSPECT_TOOLS = [
  {
    functionDeclarations: [
      { name: 'record_pass', description: 'The piece in the inspector\'s hands is good: "pass", "good", "next".', parameters: { type: 'OBJECT', properties: {} } },
      {
        name: 'record_defect',
        description: 'The inspector names a defect, e.g. "minor stain, left pocket".',
        parameters: {
          type: 'OBJECT',
          properties: {
            type: { type: 'STRING', enum: Object.keys(DEFECT_LABELS) },
            severity: { type: 'STRING', enum: ['minor', 'major', 'critical'] },
            location: { type: 'STRING', description: 'Where on the garment, in a few words' },
            operation_id: { type: 'STRING', description: 'The sewing step that most likely caused it, from the list' },
          },
          required: ['type', 'severity'],
        },
      },
    ],
  },
]

export function inspectInstruction(ops: Operation[]): string {
  return [
    'You help a garment inspector who has both hands on the garment. Keep every reply to a few words.',
    'When they say a piece is good, call record_pass. When they name a defect, call record_defect.',
    `Defect types: ${Object.entries(DEFECT_LABELS)
      .map(([k, v]) => `${k} (${v})`)
      .join(', ')}.`,
    'Severity: minor if they say minor, small or slight; critical if they say critical; otherwise major.',
    `Sewing steps: ${ops.map((o) => `${o.id} ${o.name}`).join('; ') || 'not listed'}. Pick the step whose name matches where the defect is, or leave it out.`,
    'Never invent a defect they did not say. After each call, confirm in five words or fewer.',
  ].join('\n')
}

/** A Live call -> the same shape the parser makes. */
export function fromCall(name: string | undefined, args: Record<string, unknown> | undefined, ops: Operation[]): Spoken {
  if (name === 'record_pass') return { result: 'pass' }
  if (name !== 'record_defect' || !args) return { result: 'unknown', reason: `Unknown action ${name ?? ''}` }
  const type = String(args.type ?? '') as DefectType
  if (!(type in DEFECT_LABELS)) return { result: 'unknown', reason: `Unknown defect type ${type}` }
  const sev = String(args.severity ?? 'major')
  const opId = typeof args.operation_id === 'string' && ops.some((o) => o.id === args.operation_id) ? args.operation_id : null
  return {
    result: 'fail',
    defect: { type, severity: sev === 'minor' || sev === 'critical' ? sev : 'major', location: String(args.location ?? '').slice(0, 80), likely_operation_id: opId },
  }
}

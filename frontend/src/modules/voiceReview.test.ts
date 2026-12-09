import { describe, expect, it } from 'vitest'
import sample from '@examples/time-study.json'
import { recompute, type TimeStudy } from './timeStudy'
import { applyVoiceCall, systemInstruction } from './voiceReview'

const study = sample as TimeStudy

describe('voice review', () => {
  it('"ignore cycle 3" leaves cycle 3 out and the SMV follows', () => {
    const { changes, reply } = applyVoiceCall(study, 'exclude_cycle', { index: 3 })
    expect(changes?.excluded).toContain(3)
    expect(reply).toBe('Left out cycle 3.')
    const after = recompute(study, changes!)
    expect(after.cycles.find((c) => c.index === 3)?.excluded).toBe(true)
  })

  it('puts a cycle back', () => {
    const out = recompute(study, applyVoiceCall(study, 'exclude_cycle', { index: 2 }).changes!)
    expect(applyVoiceCall(out, 'include_cycle', { index: 2 }).changes?.excluded).not.toContain(2)
  })

  it('refuses cycles that do not exist and keeps one cycle in', () => {
    expect(applyVoiceCall(study, 'exclude_cycle', { index: 99 }).changes).toBeNull()
    let s = study
    for (const c of study.cycles.slice(1)) s = recompute(s, applyVoiceCall(s, 'exclude_cycle', { index: c.index }).changes ?? {})
    const last = applyVoiceCall(s, 'exclude_cycle', { index: study.cycles[0].index })
    expect(last.changes).toBeNull()
    expect(last.reply).toMatch(/at least one/i)
  })

  it('sets rating and allowance within range only', () => {
    expect(applyVoiceCall(study, 'set_rating', { percent: 95 }).changes).toEqual({ rating: 0.95 })
    expect(applyVoiceCall(study, 'set_rating', { percent: '110' }).changes).toEqual({ rating: 1.1 })
    expect(applyVoiceCall(study, 'set_rating', { percent: 300 }).changes).toBeNull()
    expect(applyVoiceCall(study, 'set_allowance', { percent: 18 }).changes).toEqual({ allowance: 0.18 })
  })

  it('ignores unknown functions', () => {
    expect(applyVoiceCall(study, 'delete_study', {}).changes).toBeNull()
  })

  it('tells Gemini the cycles and the SMV', () => {
    const text = systemInstruction(study)
    expect(text).toContain(`SMV ${study.smv.toFixed(2)}`)
    expect(text).toContain('1: ')
  })
})

import { describe, expect, it } from 'vitest'
import sample from '@examples/time-study.json'
import { median, recompute, type TimeStudy } from './timeStudy'

const study = sample as TimeStudy

describe('time study maths', () => {
  it('median handles odd and even lengths', () => {
    expect(median([3, 1, 2])).toBe(2)
    expect(median([4, 1, 3, 2])).toBe(2.5)
    expect(median([])).toBe(0)
  })

  it('the sample agrees with its own SMV', () => {
    expect(recompute(study, {}).smv).toBeCloseTo(study.smv, 3)
  })

  it('flags the slow cycle in the sample', () => {
    const flagged = recompute(study, {}).cycles.filter((c) => c.flag)
    expect(flagged.map((c) => [c.index, c.flag])).toEqual([[3, 'slow']])
  })

  it('excluding the slow cycle lowers the SMV', () => {
    const r = recompute(study, { excluded: [3] })
    const kept = study.cycles.filter((c) => c.index !== 3).map((c) => c.duration_s)
    const expected = (kept.reduce((a, b) => a + b) / kept.length / 60) * 1.15
    expect(r.smv).toBeCloseTo(expected, 3)
    expect(r.smv).toBeLessThan(study.smv)
  })

  it('applies rating and allowance as ratios', () => {
    const r = recompute(study, { rating: 1.1, allowance: 0.2 })
    expect(r.smv).toBeCloseTo(study.observed_min * 1.1 * 1.2, 2)
  })
})

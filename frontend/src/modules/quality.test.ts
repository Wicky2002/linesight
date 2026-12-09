import { describe, expect, it } from 'vitest'
import { normalizeInspection } from './quality'

describe('normalizeInspection', () => {
  it('fills in fields the seed documents leave out', () => {
    const seed = { id: 'in-1', result: 'pass' as const, defects: [], created_at: '2026-12-07T03:00:00+00:00' }
    const i = normalizeInspection(seed)
    expect(i.reasons).toEqual([])
    expect(i.notes).toBe('')
    expect(i.result).toBe('pass')
  })

  it('keeps defects and gives them a box', () => {
    const i = normalizeInspection({
      id: 'in-2',
      defects: [{ type: 'stain', severity: 'major', likely_operation_id: 'op-07', confidence: 0.8 } as never],
    })
    expect(i.defects[0].box_2d).toEqual([])
    expect(i.defects[0].type).toBe('stain')
  })
})

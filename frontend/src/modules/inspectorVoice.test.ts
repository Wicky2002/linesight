import { describe, expect, it } from 'vitest'
import { fromCall, parseSpoken } from './inspectorVoice'
import type { Operation } from './styles'

const OPS = [
  { id: 'op-02', name: 'Collar attach' },
  { id: 'op-03', name: 'Placket set' },
  { id: 'op-08', name: 'Label attach' },
] as Operation[]

describe('spoken inspection results', () => {
  it('reads a defect, its severity, where it is and the step', () => {
    expect(parseSpoken('Minor stain, left pocket', OPS)).toEqual({
      result: 'fail',
      defect: { type: 'stain', severity: 'minor', location: 'left pocket', likely_operation_id: null },
    })
    const r = parseSpoken('skipped stitch on the collar', OPS)
    expect(r).toMatchObject({ result: 'fail', defect: { type: 'skipped_stitches', severity: 'major', likely_operation_id: 'op-02' } })
    expect(parseSpoken('critical pucker at the placket', OPS)).toMatchObject({ defect: { type: 'wrinkled_seam', severity: 'critical', likely_operation_id: 'op-03' } })
  })

  it('keeps only the place as the location, even when "fail" and the defect nouns are said', () => {
    expect(parseSpoken('fail, major skipped stitches at the collar', OPS)).toEqual({
      result: 'fail',
      defect: { type: 'skipped_stitches', severity: 'major', location: 'collar', likely_operation_id: 'op-02' },
    })
    expect(parseSpoken('rejected, there is a small oil stain near the label', OPS)).toMatchObject({
      defect: { type: 'stain', severity: 'minor', location: 'label', likely_operation_id: 'op-08' },
    })
  })

  it('reads a pass and says when it did not understand', () => {
    expect(parseSpoken('Good.', OPS)).toEqual({ result: 'pass' })
    expect(parseSpoken('hmm the weather', OPS).result).toBe('unknown')
  })

  it('checks what Gemini Live proposes', () => {
    expect(fromCall('record_defect', { type: 'stain', severity: 'minor', operation_id: 'op-99' }, OPS)).toMatchObject({
      defect: { type: 'stain', severity: 'minor', likely_operation_id: null },
    })
    expect(fromCall('record_defect', { type: 'laser' }, OPS).result).toBe('unknown')
    expect(fromCall('record_pass', {}, OPS)).toEqual({ result: 'pass' })
  })
})

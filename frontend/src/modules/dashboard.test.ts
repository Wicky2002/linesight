import { afterEach, describe, expect, it, vi } from 'vitest'
import { factoryDay, loadDashboard, summarizeInspections } from './dashboard'

afterEach(() => vi.unstubAllGlobals())

describe('factoryDay', () => {
  it('uses Sri Lanka time', () => {
    // 20:00 UTC on 7 Dec is 01:30 on 8 Dec in Colombo
    expect(factoryDay(0, new Date('2026-12-07T20:00:00Z'))).toBe('2026-12-08')
    expect(factoryDay(-1, new Date('2026-12-07T20:00:00Z'))).toBe('2026-12-07')
  })
})

describe('summarizeInspections', () => {
  it('works out defect rate and top defect per line', () => {
    const rows = [
      { line_id: 'L1', result: 'fail', defects: [{ type: 'stain' }] },
      { line_id: 'L1', result: 'fail', defects: [{ type: 'skipped_stitches' }, { type: 'stain' }] },
      { line_id: 'L1', result: 'pass', defects: [] },
      { line_id: 'L1', result: 'check_by_hand', defects: [] },
      { line_id: 'L2', result: 'pass' },
    ]
    const s = summarizeInspections(rows)
    expect(s.L1).toEqual({ inspections: 4, failed: 2, defect_rate: 50, top_defect: 'stain' })
    expect(s.L2).toEqual({ inspections: 1, failed: 0, defect_rate: 0, top_defect: null })
  })
})

describe('loadDashboard', () => {
  it('builds the summary from real inspections and approvals when /dashboard/summary is missing', async () => {
    const routes: Record<string, unknown> = {
      '/api/quality/inspections?date=2026-12-07&limit=200': [
        { line_id: 'L1', result: 'fail', defects: [{ type: 'stain' }] },
        { line_id: 'L1', result: 'pass', defects: [] },
      ],
      '/api/approvals?status=pending': [{ id: 'a' }, { id: 'b' }],
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url in routes ? new Response(JSON.stringify(routes[url]), { status: 200 }) : new Response('{"detail":"Not Found"}', { status: 404 }),
      ),
    )
    const { data, sources } = await loadDashboard('2026-12-07')
    expect(sources).toEqual({ quality: true, approvals: true, production: false })
    expect(data.pending_approvals).toBe(2)
    const l1 = data.lines.find((l) => l.line_id === 'L1')!
    expect(l1.inspections).toBe(2)
    expect(l1.defect_rate).toBe(50)
    expect(data.lines.find((l) => l.line_id === 'L2')!.inspections).toBe(0)
  })
})

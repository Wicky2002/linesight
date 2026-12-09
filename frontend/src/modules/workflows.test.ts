import { afterEach, describe, expect, it, vi } from 'vitest'
import { WorkflowRejected, draftWorkflow, summaryLines } from './workflows'

afterEach(() => vi.unstubAllGlobals())

describe('summaryLines', () => {
  it("splits the builder's summary into labelled steps", () => {
    const s = 'When: each time an inline inspection is saved.\nIf: defect rate is above 3%.\nThen: alert the line supervisor by chat.'
    expect(summaryLines(s)).toEqual([
      { label: 'When', text: 'each time an inline inspection is saved.' },
      { label: 'If', text: 'defect rate is above 3%.' },
      { label: 'Then', text: 'alert the line supervisor by chat.' },
    ])
  })
})

describe('draftWorkflow', () => {
  it('turns a 422 into WorkflowRejected with the unsupported parts', async () => {
    const body = JSON.stringify({ detail: { message: "LineSight can't do part of this request.", unsupported: ['Ranking individual workers'] } })
    vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status: 422 })))
    const err = await draftWorkflow('rank the slowest workers').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(WorkflowRejected)
    expect((err as WorkflowRejected).unsupported).toEqual(['Ranking individual workers'])
  })
})

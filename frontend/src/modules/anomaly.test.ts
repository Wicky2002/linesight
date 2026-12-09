import { describe, expect, it } from 'vitest'
import { features, patchScores, scoreFeatures, type AnomalyModel } from './anomaly'
import fixture from './anomaly.fixture.json'

// The same test image the Python side used to write the fixture.
function image(seed: number, size: number): Float64Array {
  const rgb = new Float64Array(size * size * 3)
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const i = (y * size + x) * 3
      rgb[i] = (x * 7 + y * 3 + seed * 11) % 256
      rgb[i + 1] = (x * y + seed) % 256
      rgb[i + 2] = (x + 2 * y) % 256
    }
  return rgb
}

describe('anomaly model in the browser', () => {
  const model = fixture.model as unknown as AnomalyModel
  const feats = features(image(fixture.seed, model.size), model.size, model.patch, model.stride)

  it('computes the same patch features as the backend', () => {
    for (const [i, want] of Object.entries(fixture.features_at)) {
      const got = Array.from(feats.slice(Number(i) * 10, Number(i) * 10 + 10))
      got.forEach((v, d) => expect(v).toBeCloseTo(want[d], 5))
    }
  })

  it('gives the same scores', () => {
    const s = patchScores(model, feats)
    for (const [i, want] of Object.entries(fixture.patch_scores_at)) expect(s[Number(i)]).toBeCloseTo(want, 3)
    const r = scoreFeatures(model, feats)
    expect(r.score).toBeCloseTo(fixture.score, 3)
    expect(r.flagged).toBe(fixture.score > model.threshold)
    expect(r.heatmap).toHaveLength(r.grid * r.grid)
    if (r.flagged) expect(r.box).toHaveLength(4)
  })
})

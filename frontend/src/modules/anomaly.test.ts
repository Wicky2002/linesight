import { describe, expect, it } from 'vitest'
import { detailFeatures, detailScores, features, patchScores, scoreFeatures, shrink, type AnomalyModel } from './anomaly'
import detailFixture from './anomaly.detail.fixture.json'
import fixture from './anomaly.fixture.json'

// The same test image the Python side used to write the fixture.
function image(seed: number, size: number, height = size): Float64Array {
  const rgb = new Float64Array(size * height * 3)
  for (let y = 0; y < height; y++)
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

describe('the detail check in the browser', () => {
  const detail = detailFixture.model
  const feats = detailFeatures(image(detailFixture.seed, detail.size), detail)

  it('computes the same features and scores as the backend', () => {
    for (const [i, want] of Object.entries(detailFixture.features_at)) {
      const at = Number(i) * detail.dims
      feats.slice(at, at + detail.dims).forEach((v, k) => expect(v).toBeCloseTo(want[k], 5))
    }
    const s = detailScores(detail, feats)
    for (const [i, want] of Object.entries(detailFixture.scores_at)) expect(s[Number(i)]).toBeCloseTo(want, 3)
  })

  it('shrinks a photo as OpenCV does, to within a grey level', () => {
    const { seed, w, h, size, at } = detailFixture.shrink
    const rgb = image(seed, w, h)
    const rgba = new Uint8ClampedArray(w * h * 4)
    for (let i = 0; i < w * h; i++) rgba.set([rgb[i * 3], rgb[i * 3 + 1], rgb[i * 3 + 2], 255], i * 4)
    const small = shrink(rgba, w, h, size)
    for (const [i, want] of Object.entries(at))
      want.forEach((v, c) => expect(Math.abs(small[Number(i) * 3 + c] - v)).toBeLessThanOrEqual(1))
  })

  it('flags a piece that only the detail check finds odd', () => {
    const model = { ...fixture.model, threshold: 1e6, detail } as unknown as AnomalyModel
    const base = features(image(fixture.seed, model.size), model.size, model.patch, model.stride)
    expect(scoreFeatures(model, base).flagged).toBe(false)
    const worst = Math.max(...detailScores(detail, feats)) / detail.threshold
    expect(scoreFeatures(model, base, feats).ratio).toBeCloseTo(worst, 3)
    expect(scoreFeatures(model, base, feats).flagged).toBe(worst > 1)
  })
})

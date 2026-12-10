# Gemini quality check on real fabric photos

Measured 10 Dec 2026 with the app's own check (`app/quality/check.py`: golden sample + piece, each sent as
the photo and a contrast-boosted copy, defects returned with boxes). Model: `gemini-3.5-flash-lite`, because
`gemini-3.8-flash` and the other Flash models were returning 503 "high demand" at the time.

The photos are from two public datasets of **real** fabric (not garments from our line): AITEX fabrics 02
and 03 and MVTec AD carpet, prepared as in [anomaly-real-fabric.md](anomaly-real-fabric.md). Per set, one
good photo is the golden sample; 10 defective photos (spread across the defect types) and 5 other good
photos are checked. The pick is fixed (seed 7). A box "on the defect" overlaps the dataset's own defect
mask.

| Set | Defects caught (fail) | Box on the actual defect | Good photos passed | Good photos failed |
|---|---|---|---|---|
| AITEX fabric 02 | 8 of 10 | 7 of 8 | 5 of 5 | 0 |
| AITEX fabric 03 | 8 of 10 | 7 of 8 | 5 of 5 | 0 |
| MVTec carpet | 10 of 10 | 10 of 10 | 5 of 5 | 0 |
| **All** | **26 of 30 (87%)** | **24 of 26 (92%)** | **15 of 15** | **0** |

No photo was sent to "check by hand". Median time per photo: 11.7 s.

Missed (called good): AITEX fabric 02 defect 023 (2 of 2), fabric 03 defect 010 (1 of 2) and 022 (1 of 2).
Caught every MVTec carpet defect type (color, cut, hole, metal contamination, thread), 2 of each.

## How to read this

- It is a small sample (45 photos), so treat 87% as "most real fabric defects", not a precise rate.
- Compare with the small anomaly model on the same datasets: it caught 7-34% of defects. This is why the
  app sends pieces to Gemini until the anomaly model has proven itself, and why Gemini, not the anomaly
  model, is what finds defects.
- These are fabric close-ups, not whole garments on a line, and the golden sample is another patch of the
  same fabric. Garment results come from our own planted-defect photos ([quality.md](quality.md)).

## Reproduce

```
cd <prepared>/..
python <repo>/backend/scripts/eval_quality_fabric.py <prepared> <unpacked> results.jsonl
```

Calls Gemini once per photo with the key in `.env`; set `QUALITY_MODEL` to choose the model.

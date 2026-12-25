# Quality checks on real sewing stitches (StitchingNet)

Measured 10 Dec 2026 on StitchingNet (Jung et al., Konkuk University; Mendeley Data,
doi:10.17632/6tdthsjgfc.1, CC BY-NC 4.0): 224 x 224 photos of real stitches sewn on an industrial machine,
"normal" plus ten defect classes per fabric. We used two fabrics, cotton and denim (poly thread). The
images are not in this repo.

## Small anomaly model (no Gemini)

Trained only on good stitches of one fabric (same split as `train_anomaly.py`), scored on the held-out
good photos and on every defective photo of that fabric. `backend/scripts/eval_anomaly_thresholds.py`.
Measured again 25 Dec 2026 with the newer checks ([what each one is](anomaly-real-fabric.md)). Nothing in them was
tuned on stitches.

| At the app's threshold | Cotton caught | Denim caught | Both | False alarms |
|---|---:|---:|---:|---:|
| 1 check (10 Dec) | 440 of 1174 | 446 of 1078 | 39% | 0 of 84 |
| 2 checks (a tablet, offline) | 792 of 1174 | 701 of 1078 | 66% | 0 of 84 |
| 3 checks (the server) | 857 of 1174 | 739 of 1078 | **71%** | 1 of 84 |

AUROC, 1 → 2 → 3 checks: cotton 0.950 → 0.950 → 0.952, denim 0.983 → 0.966 → 0.954.

**The third check adds little here.** With 5% false alarms allowed, two checks and three catch the same
(1859 and 1851 of 2252): in these close-ups a fault is a small change in the thread, which the light checks see.

| Defect, 3 checks | Cotton | Denim |
|---|---:|---:|
| Pinched fabric | 108 of 108 | 106 of 106 |
| Needle mark | 108 of 108 | 107 of 115 |
| Puckering | 89 of 104 | 100 of 102 |
| Stain and damage | 101 of 108 | 80 of 100 |
| Overlapped stitch | 120 of 120 | 63 of 101 |
| Broken stitch | 102 of 112 | 64 of 107 |
| Thread sagging | 83 of 108 | 51 of 108 |
| Bobbin thread pulling up | 23 of 144 | 115 of 116 |
| Crooked seam | 87 of 118 | 28 of 117 |
| Skipped stitch | 36 of 144 | 25 of 106 |

Skipped stitches are the weak spot: the thread looks normal, there is just less of it.

## Gemini quality check (golden sample vs piece)

The app's own check (`app/quality/check.py`). Per fabric: one normal photo is the golden sample; 3 photos
of each defect class and 10 other normal photos are checked (fixed pick, seed 7). One call per photo,
mostly answered by `gemini-3.5-flash-lite` (the main model was busy, then out of daily quota).
`backend/scripts/eval_quality_fabric.py --sets stitch-cotton-poly stitch-denim-poly --per-set-bad 30 --per-set-good 10`.

| | Defects caught (fail) | Good stitches passed | Good stitches failed |
|---|---:|---:|---:|
| Cotton | 18 of 30 | 9 of 9 | 0 |
| Denim | 17 of 30 | 9 of 10 | 1 |
| **Both** | **35 of 60 (58%)** | **18 of 19** | **1** |

One further photo got no answer (Gemini 504 timeout) and is left out. Median 26 s per photo.

| Defect class | Caught |
|---|---:|
| Broken stitch | 6 of 6 |
| Stain and damage | 6 of 6 |
| Pinched fabric | 5 of 6 |
| Thread sagging | 5 of 6 |
| Crooked seam | 4 of 6 |
| Needle mark | 3 of 6 |
| Skipped stitch | 3 of 6 |
| Overlapped stitch | 2 of 6 |
| Puckering | 1 of 6 |
| Bobbin thread pulling up | 0 of 6 |

## What this means

- Gemini finds the obvious faults (broken stitches, stains, pinched fabric, sagging thread) but misses
  subtle ones in a small 224 px close-up (puckering, bobbin thread), at least with the lite model.
- The small model, once trained on ~100 good photos of a style, is the stronger detector on stitches;
  Gemini is better at saying *what* the defect is, where, and which operation caused it, and needs no
  training for a new style.
- So both stay in the pipeline: the small model screens every piece, Gemini explains and boxes what it flags.

## Reproduce

```
python backend/scripts/prep_stitchingnet.py <unzipped>/StitchingNet <prepared> A C
python backend/scripts/eval_anomaly_thresholds.py <prepared>/stitch-cotton-poly <prepared>/stitch-denim-poly
python backend/scripts/eval_quality_fabric.py <prepared> <unzipped> out.jsonl --sets stitch-cotton-poly stitch-denim-poly --per-set-bad 30 --per-set-good 10
```

Citation: W.-K. Jung, J. Kang, W. Kwon, H. Kim, "StitchingNet and deep transfer learning method for sewing
stitch defect detection", Journal of Computational Design and Engineering 12(4), 2025, 140-154,
doi:10.1093/jcde/qwaf037.

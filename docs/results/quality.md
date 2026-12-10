# Inline quality check (#6)

Measured 10 Dec 2026 with the app's own check (`app/quality/check.py`: golden sample + piece, each sent as
the photo and a contrast-boosted copy, defects returned with boxes). Model: `gemini-3.5-flash`
(`QUALITY_MODEL`).

## Photos

**StitchingNet**: close-ups of real industrial seams, 224 × 224 px, 11 fabrics, each with normal seams and
10 sewing defect types ([source and licence](#source-and-licence)). This is the closest public match to an
inline check on a sewing line: same seam, same fabric, good and bad.

Per fabric, with a fixed random pick (seed 7): one normal photo is the golden sample, 3 other normals and
1 photo of each defect type are checked. The run was stopped for time after **86 photos (fabrics A–G, G
partly)**; one call failed (network) and is left out, so 85 are scored.

## Results

| | Result |
|---|---|
| **Defects caught** (`fail`) | **52 of 64 (81%)** |
| **Normal seams passed** | **16 of 21 (76%)**: 5 false alarms, all on fabrics A (cotton) and B (linen) |
| Sent to "check by hand" | 0 |
| Time per photo | about 10–30 s (Gemini was busy and retrying) |

By defect type:

| Defect type | Caught |
|---|---|
| Broken stitch | 7 of 7 |
| Pinched fabric | 7 of 7 |
| Crooked seam | 7 of 7 |
| Thread sagging | 7 of 7 |
| Overlapped stitch | 6 of 6 |
| Stain and damage | 5 of 6 |
| Skipped stitch | 5 of 7 |
| Puckering | 4 of 6 |
| Needle mark | 3 of 5 |
| Bobbin thread pulling up | **1 of 6** |

Missed most: **bobbin thread pulling up** (the lower thread showing on top, a colour detail the model
does not treat as a defect) and fine **needle marks**. The verdict (`fail`) is right more often than the
defect *type*: e.g. a skipped stitch is sometimes reported as a wrinkled seam. The type is a hint for the
inspector; the verdict is what the line acts on.

## How to read this

- A small sample (85 photos), so treat 81% as "most stitch defects", not a precise rate.
- **False alarms:** the prompt is strict (a stitch that differs from the golden sample counts), and two
  good seams never look exactly alike, so about 1 in 4 good pieces was flagged, all on cotton and linen.
  Every `fail` is shown to the inspector with a box and a reason, so a false alarm costs a second look,
  not a rejected garment. Telling the model to ignore normal variation is the next thing to try.
- These are seam close-ups at 224 px, smaller than a phone photo of a garment. On the line, photograph
  the seam close up, like these.
- Results on real woven fabric and carpet (AITEX, MVTec): [quality-real-fabric.md](quality-real-fabric.md).

## Try it

Four of these photos are in [`samples/photos/quality/`](../../samples/photos/quality/) (golden, one
normal, two planted defects), with the command to run them.

## Reproduce

```
cd backend
python scripts/eval_quality_stitchingnet.py <StitchingNet folder> results.csv            # all 11 fabrics
python scripts/eval_quality_stitchingnet.py <StitchingNet folder> results.csv --fabrics A,B
```

One Gemini call per photo with the key in `.env`; set `QUALITY_MODEL` to choose the model.

## Source and licence

StitchingNet, https://doi.org/10.17632/6tdthsjgfc.1, **CC BY-NC 4.0** (non-commercial, credit required).
Jung, W.-K., Kang, J., Kwon, W. and Kim, H., *StitchingNet and deep transfer learning method for sewing
stitch defect detection*, Journal of Computational Design and Engineering 12(4), 2025,
https://doi.org/10.1093/jcde/qwaf037.

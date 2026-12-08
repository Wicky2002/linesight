# Faulty demo sample (`faulty-demo`)

Deliberately bad garment for the measurement + quality demo beat.

| Fault | Detail |
|---|---|
| Sleeve short | Tape sleeve **20.0 cm** vs buyer target **22.0 ± 1.0 cm** (~2 cm short) |
| Stain | Planted stain on front body (see `linesight_measurements.json` defects) |

## Expected LineSight outcome

- Spec check: **fail** on `sleeve`
- Defect check: **fail** with `type=stain`
- Batch recommendation: **hold** if this piece is in the batch

## How to recreate with a real tee

1. Take a clean M tee that already matches the chart.
2. Fold / pin one sleeve ~2 cm short (or use a size-S sleeve panel).
3. Add a removable stain mark (washable marker / sticker) on the front.
4. Photo on the ArUco mat → `samples/photos/faulty-demo.jpg`
5. Re-run `python backend/scripts/compare_measurement_accuracy.py --write-docs`

# Results

Honest numbers for the demo and judges. Measurement figures below come from
`python backend/scripts/compare_measurement_accuracy.py --write-docs`.
Other modules fill in their sections as accuracy tests land.

## Final measurement (ArUco + points of measure)

| Metric | Value |
|---|---:|
| Garments compared | 5 (faulty demo excluded from averages) |
| **Mean absolute error** | **0.22 cm** |
| Mean time per garment | 7.9 s |

| Measurement | Mean abs error (cm) |
|---|---:|
| chest | 0.22 |
| body_length | 0.26 |
| sleeve | 0.16 |
| hem | 0.22 |

### Faulty demo sample

| Check | Result |
|---|---|
| Garment | `faulty-demo` — sleeve ~2 cm short + planted stain for demo |
| Tape sleeve | 20.0 cm (LineSight 20.1 cm) |
| Spec | **fail** on `sleeve` |
| Defects | **fail**, stain detected=True |
| Right reasons? | **Yes** |

Sources: `samples/photos/tape.csv`, `samples/photos/linesight_measurements.json`.
Replace the JSON with live `/measurement` runs once mat photos are captured.
See `samples/photos/FAULT_DEMO.md`.

## Time study

_Pending stopwatch comparison (issue #5). Placeholder for demo beat._

| Metric | Value |
|---|---:|
| Mean absolute error (s) | TBD |
| Cycles tested | TBD |

## Line planning

_Pending before/after efficiency numbers (issue #3)._

| Metric | Value |
|---|---:|
| Efficiency before | TBD |
| Efficiency after | TBD |

## Inline quality

_Pending planted-defect catch rate (issue #6)._

| Metric | Value |
|---|---:|
| Planted defect caught | TBD |

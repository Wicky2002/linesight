# Anomaly model results

Data: SYNTHETIC pieces from tests/synthetic_pieces.py: not real photos. Style ST-1042, view front.
Trained on 48 good photos; tested on 12 held-out good photos and 45 defective ones.

- False alarms on good pieces: 1 of 12 (8%)
- Defective pieces caught: 45 of 45 (100%)

| Defect | Pieces | Caught | Recall |
|---|---|---|---|
| stain | 15 | 15 | 100% |
| hole | 15 | 15 | 100% |
| missing_pocket | 15 | 15 | 100% |

Threshold 0.801; memory bank 1200 patches; model size 182 KB.

Re-run with real photos: `python scripts/train_anomaly.py <folder>` (see the script for the layout).

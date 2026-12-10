# Results

Numbers for the demo and the judges. Every number shown in the video comes from one of these
pages. A page that says "Not measured yet" has no number to quote.

| Module | Page | Written by |
|---|---|---|
| Time study vs stopwatch (#5) | [results/time-study.md](results/time-study.md) | `backend/scripts/eval_time_study.py` |
| Final measurement vs tape (#10) | [results/measurement.md](results/measurement.md) | `backend/scripts/compare_measurement_accuracy.py --write-docs` |
| Inline quality, planted defects (#6) | [results/quality.md](results/quality.md) | by hand |
| Anomaly model, synthetic pieces | [results/anomaly.md](results/anomaly.md) | `backend/scripts/train_anomaly.py --synthetic` (real photos: pass a folder) |
| Anomaly model, real fabric (AITEX, MVTec carpet) | [results/anomaly-real-fabric.md](results/anomaly-real-fabric.md) | `backend/scripts/prep_fabric_datasets.py`, `train_anomaly.py`, `eval_anomaly_thresholds.py` |
| Gemini quality check, real fabric (AITEX, MVTec carpet) | [results/quality-real-fabric.md](results/quality-real-fabric.md) | `backend/scripts/eval_quality_fabric.py` |
| Quality checks, real sewing stitches (StitchingNet) | [results/quality-stitches.md](results/quality-stitches.md) | `backend/scripts/prep_stitchingnet.py`, `eval_quality_fabric.py`, `eval_anomaly_thresholds.py` |
| Time study, our own folding and sewing clips | [results/time-study-real.md](results/time-study-real.md) | `samples/videos/stopwatch.csv` |
| Line planning before/after (#3) | from the line planning screen on the real seed style | by hand |

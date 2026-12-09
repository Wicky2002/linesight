# Measurement accuracy photos (#10)

Nothing here has been measured yet. `*.example.*` files are **made-up numbers** that only show
the format; a report built from them is stamped "EXAMPLE DATA, NOT MEASURED".

## How to measure

1. Print `samples/mat/mat.pdf` at **100% scale** (4 A4 pages). Tape the sheets at the corners of a
   100 × 90 cm rectangle on a table, marker 0 top-left, then 1, 2, 3 clockwise. Check both
   diagonals are 134.5 cm.
2. Take 5 or more ST-1042 size M polos. For each, measure chest width, body length and sleeve
   length with a tape (see `POINT_GUIDE` in `backend/app/measurement/points.py`) and add a row
   to `tape.csv` (same columns as `tape.example.csv`).
3. Make one **faulty demo** garment: a polo with one sleeve hemmed about 2 cm short. Add it as
   `faulty-demo`.
4. Photograph each garment flat on the mat from above (whole rectangle in frame) and run it
   through `POST /measurement/check` (or the Final measurement screen). Record each result and
   the seconds it took in `linesight_measurements.json` (same shape as the example).
5. `python backend/scripts/compare_measurement_accuracy.py --write-docs` writes
   `docs/results/measurement.md`.

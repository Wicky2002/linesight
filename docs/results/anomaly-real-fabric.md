# Anomaly model on real fabric photos

Measured 10 Dec 2026, and again 23 Dec 2026 after adding the detail check, on two public datasets of **real** fabric (not garments from our line, and not our
camera). Each model was trained only on photos of good fabric, then tested on a fifth of the good photos it
never saw and on every defective photo.

## Results at the model's own threshold

"Before" is the model with only its first check (128 x 128, looks at what is where). "Now" adds the detail
check (256 x 256, looks for small marks) beside it; a photo is flagged when either check flags it.

| Set | Good photos (train / test) | False alarms, before → now | Defects caught, before → now | AUROC, before → now |
|---|---|---|---|---|
| AITEX fabric 00 | 256 / 64 | 1 → 2 of 64 | 1 → 4 of 7 | 0.97 → 0.93 |
| AITEX fabric 01 | 256 / 64 | 0 → 2 of 64 | 1 → 9 of 12 | 0.96 → 0.99 |
| AITEX fabric 03 | 256 / 64 | 0 → 1 of 64 | 2 → 10 of 29 | 0.64 → 0.92 |
| AITEX fabric 04 | 256 / 64 | 0 → 3 of 64 | 0 → 4 of 9 | 0.70 → 0.94 |
| AITEX fabric 06 | 256 / 64 | 0 → 0 of 64 | 0 → 3 of 6 | 0.77 → 0.96 |
| MVTec AD carpet | 247 / 61 | 0 → 2 of 61 | 14 → 52 of 89 | 0.82 → 0.90 |
| **These six together** | | **1 → 10 of 381 (2.6%)** | **18 → 82 of 152 (12% → 54%)** | |
| AITEX fabric 02 (used for tuning) | 256 / 64 | 0 → 1 of 64 | 13 → 29 of 38 | 0.79 → 0.99 |

AUROC is the chance that a random defective photo scores higher than a random good one (0.5 = guessing,
1.0 = perfect).

The photo size, patch size and features were chosen on fabric 02 only, so its row flatters the model; quote the
six together. One choice came later: a first run on every set showed that a threshold set by the single worst
good photo was too cautious, so it became the level about 3% of good photos pass.

By defect type, now:

| Set | Defect (dataset's own code or name) | Caught |
|---|---|---|
| AITEX fabric 00 | 002 / 022 | 3 of 3 / 1 of 4 |
| AITEX fabric 01 | 002 / 019 / 023 / 030 / 036 | 2 of 5 / 1 of 1 / 2 of 2 / 3 of 3 / 1 of 1 |
| AITEX fabric 02 | 002 / 006 / 019 / 023 / 030 | 0 of 1 / 7 of 7 / 16 of 23 / 2 of 3 / 4 of 4 |
| AITEX fabric 03 | 010 / 016 / 019 / 022 / 025 / 030 | 2 of 9 / 3 of 3 / 0 of 5 / 2 of 3 / 1 of 5 / 2 of 4 |
| AITEX fabric 04 | 006 / 019 / 029 / 030 | 1 of 1 / 3 of 5 / 0 of 1 / 0 of 2 |
| AITEX fabric 06 | 019 / 022 | 3 of 4 / 0 of 2 |
| MVTec carpet | color / cut / hole / metal_contamination / thread | 15 of 19 / 12 of 17 / 15 of 17 / 2 of 17 / 8 of 19 |

## What this means

- The model now catches about half the defects on fabric it was not tuned on, with a false alarm on about
  1 good photo in 40. A false alarm costs one look by Gemini or a person.
- It still misses nearly half, so **it cannot pass pieces on its own**, and the app doesn't let it: a piece
  passes on the model alone only once the model has caught at least 95% of 20 or more defects that inspectors
  confirmed. Until then Gemini checks every piece.
- The detail check does not know where things belong. Only the first check finds a missing pocket, which is why
  both run.
- It needs many good photos. These models had about 250; one trained on 60 carpet photos caught only 3 of 10
  defects in a quick check.
- The browser gives the same answer as the server: 16 of 16 carpet photos agreed, scores within 0.004, about
  0.13 s a photo on a laptop.
- Still weak: metal specks on carpet and several AITEX codes with few photos. Methods that use a pretrained
  network's features score higher on these benchmarks, at the cost of a much larger download for the tablet.
- Do not quote the synthetic numbers in [anomaly.md](anomaly.md) as accuracy. Quote these, and say they
  are public fabric datasets, not our line.

## Data and licences

The images are **not** in this repo; neither licence allows it. Download them yourself:

- **AITEX Fabric Image Database (AFID)**: https://www.aitex.es/afid/ (`Defect_images`, `NODefect_images`,
  `Mask_images`). 256 x 4096 strips of 7 fabrics; we used 00 to 04 and 06 (05 has one defect
  image). Each strip is cut into 16 squares: every square of a good strip is a good photo, and each defect
  image gives one defective photo, the square holding most of its defect mask. The defect codes are listed in
  the paper. Cite (as the AITEX page asks): J. Silvestre-Blanes et al., "AFID: a public fabric image database
  for defect detection", AUTEX Research Journal, No. 4, 2019.
- **MVTec AD, carpet**: https://www.mvtec.com/company/research/datasets/mvtec-ad (`carpet.tar.xz`),
  licence CC BY-NC-SA 4.0 (no commercial use). Good = `train/good` + `test/good`; defective = `test/<type>`.
  Cite: P. Bergmann et al., "MVTec AD: A Comprehensive Real-World Dataset for Unsupervised Anomaly
  Detection", CVPR 2019.

## Reproduce

```
python backend/scripts/prep_fabric_datasets.py <unpacked> <prepared>
cd <prepared>
python <repo>/backend/scripts/train_anomaly.py aitex-fabric-02 --style aitex-fabric-02 --view fabric --report <out>.md
python <repo>/backend/scripts/eval_anomaly_thresholds.py aitex-fabric-00 aitex-fabric-01 aitex-fabric-02 aitex-fabric-03 aitex-fabric-04 aitex-fabric-06 mvtec-carpet
```

The split is fixed (seed 1), so the same files give the same numbers.

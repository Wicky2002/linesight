# Anomaly model on real fabric photos

Measured 10, 23 and 25 Dec 2026, as each check was added, on two public datasets of **real** fabric (not
garments from our line, and not our camera). Each model was trained only on photos of good fabric, then tested
on a fifth of the good photos it never saw and on every defective photo. Real sewing stitches:
[quality-stitches.md](quality-stitches.md).

## Results at the model's own threshold

- **1 check** (position, 128 x 128): what is where.
- **2 checks** (+ detail, 256 x 256): small marks. This is what a tablet runs offline.
- **3 checks** (+ a pretrained network, ResNet-18): this is what the server runs.

A photo is flagged when any check flags it.

| Set | Good photos (train / test) | False alarms: 1 → 2 → 3 checks | Defects caught: 1 → 2 → 3 checks | AUROC: 1 → 2 → 3 checks |
|---|---|---|---|---|
| AITEX fabric 00 | 256 / 64 | 1 → 2 → 2 of 64 | 1 → 4 → 4 of 7 | 0.97 → 0.93 → 0.94 |
| AITEX fabric 01 | 256 / 64 | 0 → 2 → 2 of 64 | 1 → 9 → 10 of 12 | 0.96 → 0.99 → 0.99 |
| AITEX fabric 03 | 256 / 64 | 0 → 1 → 1 of 64 | 2 → 10 → 11 of 29 | 0.64 → 0.92 → 0.91 |
| AITEX fabric 04 | 256 / 64 | 0 → 3 → 4 of 64 | 0 → 4 → 5 of 9 | 0.70 → 0.94 → 0.90 |
| AITEX fabric 06 | 256 / 64 | 0 → 0 → 1 of 64 | 0 → 3 → 3 of 6 | 0.77 → 0.96 → 0.87 |
| MVTec AD carpet | 247 / 61 | 0 → 2 → 2 of 61 | 14 → 52 → 83 of 89 | 0.82 → 0.90 → 0.98 |
| **These six together** | | **1 → 10 → 12 of 381 (3.1%)** | **18 → 82 → 116 of 152 (12% → 54% → 76%)** | |
| AITEX fabric 02 (used for tuning) | 256 / 64 | 0 → 1 → 3 of 64 | 13 → 29 → 31 of 38 | 0.79 → 0.99 → 0.98 |

AUROC is the chance that a random defective photo scores higher than a random good one (0.5 = guessing,
1.0 = perfect).

**Nearly all of the third check's gain is on one set.** On carpet it adds 31 defects; on the five AITEX fabrics
together it adds 3 (30 → 33 of 63) and 2 false alarms.

Photo sizes, patch sizes, features and network layers were chosen on fabric 02 only, so its row flatters the
model; quote the six together. Two choices came after seeing other sets: the threshold became the level about 3%
of good photos pass (the single worst good photo was too cautious), and the network check learns from at most 120
photos, because on carpet 60 to 100 did nearly as well as 247.

By defect type, 2 → 3 checks:

| Set | Defect (dataset's own code or name) | Caught |
|---|---|---|
| AITEX fabric 00 | 002 / 022 | 3 → 3 of 3 / 1 → 1 of 4 |
| AITEX fabric 01 | 002 / 019 / 023 / 030 / 036 | 2 → 3 of 5 / 1 → 1 of 1 / 2 → 2 of 2 / 3 → 3 of 3 / 1 → 1 of 1 |
| AITEX fabric 02 | 002 / 006 / 019 / 023 / 030 | 0 → 0 of 1 / 7 → 7 of 7 / 16 → 17 of 23 / 2 → 3 of 3 / 4 → 4 of 4 |
| AITEX fabric 03 | 010 / 016 / 019 / 022 / 025 / 030 | 2 → 2 of 9 / 3 → 3 of 3 / 0 → 0 of 5 / 2 → 3 of 3 / 1 → 1 of 5 / 2 → 2 of 4 |
| AITEX fabric 04 | 006 / 019 / 029 / 030 | 1 → 1 of 1 / 3 → 4 of 5 / 0 → 0 of 1 / 0 → 0 of 2 |
| AITEX fabric 06 | 019 / 022 | 3 → 3 of 4 / 0 → 0 of 2 |
| MVTec carpet | color / cut / hole / metal_contamination / thread | 15 → 18 of 19 / 12 → 17 of 17 / 15 → 17 of 17 / 2 → 14 of 17 / 8 → 17 of 19 |

## What this means

- The server catches about three quarters of the defects on fabric it was not tuned on, a tablet offline about
  half, each with a false alarm on about 1 good photo in 30 to 40. A false alarm costs one look by Gemini or a
  person.
- It still misses about a quarter, so **it cannot pass pieces on its own**, and the app doesn't let it: a piece
  passes on the model alone only once the model has caught at least 95% of 20 or more defects that inspectors
  confirmed. Until then Gemini checks every piece.
- Each check covers something the others don't: only the position check knows where things belong, the detail
  check finds specks a few pixels wide that the network blurs away, and the network finds cuts, threads and metal.
- The network needs fewer photos. On carpet, in a test before the final version, 60 good photos were enough for
  78 of 89 defects with all three checks, against 28 with two (no false alarms on 61 good photos either way).
- For the two light checks the browser gives the same answer as the server: 16 of 16 carpet photos agreed, scores
  within 0.004, about 0.13 s a photo on a laptop.
- Still weak: several AITEX codes with few photos.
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

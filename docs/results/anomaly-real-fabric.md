# Anomaly model on real fabric photos

Measured 10 Dec 2026 on two public datasets of **real** fabric (not garments from our line, and not our
camera). Each model was trained only on photos of good fabric, then tested on a fifth of the good photos it
never saw and on every defective photo.

## Results at the model's own threshold

| Set | Good photos (train / test) | False alarms on good | Defects caught | AUROC |
|---|---|---|---|---|
| AITEX fabric 02 | 256 / 64 | 0 of 64 (0%) | 13 of 38 (34%) | 0.79 |
| AITEX fabric 03 | 256 / 64 | 0 of 64 (0%) | 2 of 29 (7%) | 0.64 |
| MVTec AD carpet | 247 / 61 | 0 of 61 (0%) | 14 of 89 (16%) | 0.82 |

AUROC is the chance that a random defective photo scores higher than a random good one (0.5 = guessing,
1.0 = perfect).

By defect type:

| Set | Defect (dataset's own code or name) | Photos | Caught |
|---|---|---|---|
| AITEX fabric 02 | 002 / 006 / 019 / 023 / 030 | 1 / 7 / 23 / 3 / 4 | 0 / 7 / 3 / 0 / 3 |
| AITEX fabric 03 | 010 / 016 / 019 / 022 / 025 / 030 | 9 / 3 / 5 / 3 / 5 / 4 | 0 / 0 / 0 / 1 / 1 / 0 |
| MVTec carpet | color / cut / hole / metal_contamination / thread | 19 / 17 / 17 / 17 / 19 | 10 / 3 / 0 / 0 / 1 |

## With a looser threshold

The threshold is the highest score of the held-out good photos plus a 25% margin, so the model almost
never raises a false alarm. Allowing some false alarms catches more:

| Set | Threshold | False alarms | Caught |
|---|---|---|---|
| AITEX fabric 02 | own (max good x 1.25) | 0% | 34% |
| | no margin (max good) | 0% | 47% |
| | 5% false alarms | 6% | 63% |
| AITEX fabric 03 | own | 0% | 7% |
| | no margin | 0% | 7% |
| | 5% false alarms | 6% | 28% |
| MVTec carpet | own | 0% | 16% |
| | no margin | 2% | 28% |
| | 5% false alarms | 5% | 53% |

## What this means

- On real fabric the anomaly model is a cautious first screen. It rarely flags good fabric, but it misses
  most defects, so **it cannot pass pieces on its own**.
- The app already doesn't let it. A piece passes on the model alone only once the model has caught at
  least 95% of 20 or more defects that inspectors confirmed; until then Gemini checks every piece. On these
  numbers no model would qualify, so Gemini keeps seeing every piece. The safety rule works as designed.
- Why it is weak: to run in the browser with no network, it shrinks each photo to 128 x 128 and describes
  each patch with 8 simple colour and edge numbers. Small defects (holes, single threads, specks) vanish at
  that size. Methods that use deep image features score much higher on these benchmarks.
- What would help: score tiles of the photo instead of the whole photo shrunk, use features from a small
  pretrained network, and set the threshold from inspector-confirmed results instead of a fixed margin.
- Do not quote the synthetic numbers in [anomaly.md](anomaly.md) as accuracy. Quote these, and say they
  are public fabric datasets, not our line.

## Data and licences

The images are **not** in this repo; neither licence allows it. Download them yourself:

- **AITEX Fabric Image Database (AFID)**: https://www.aitex.es/afid/ (`Defect_images`, `NODefect_images`,
  `Mask_images`). 256 x 4096 strips of 7 fabrics; we used fabrics 02 and 03, the two with the most defect
  images. Each strip is cut into 16 squares: every square of a good strip is a good photo, and each defect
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
python <repo>/backend/scripts/eval_anomaly_thresholds.py aitex-fabric-02 aitex-fabric-03 mvtec-carpet
```

The split is fixed (seed 1), so the same files give the same numbers.

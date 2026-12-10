# Quality check sample photos (#6)

Close-ups of one seam on denim fabric, for trying `POST /quality/check` (or the Quality screen).
Use `golden.jpg` as the golden sample and any other photo as the piece.

| File | What it is | Expected result |
|---|---|---|
| `golden.jpg` | Normal seam (the golden sample) | — |
| `good-01.jpg` | Another normal seam | `pass` |
| `defect-pinched-fabric.jpg` | Pinched fabric along the seam (planted defect) | `fail` (wrinkled seam) |
| `defect-broken-stitch.jpg` | Broken stitch (planted defect) | `fail` |

```powershell
$dir = "samples\photos\quality"
Invoke-RestMethod -Uri http://localhost:8000/quality/check -Method Post -Headers @{ "X-Dev-User" = "u-qi" } `
  -Form @{ piece = (Get-Item "$dir\defect-pinched-fabric.jpg"); golden = (Get-Item "$dir\golden.jpg"); style_id = "ST-1042"; line_id = "L1" }
```

Results on a larger set from the same dataset: [docs/results/quality.md](../../../docs/results/quality.md).

## Source and licence

From **StitchingNet** (Denim-Poly: `C_00_161`, `C_00_150`, `C_03_007`, `C_02_051`), renamed.
Jung, W.-K., Kang, J., Kwon, W. and Kim, H., *StitchingNet and deep transfer learning method for sewing
stitch defect detection*, Journal of Computational Design and Engineering 12(4), 2025,
https://doi.org/10.1093/jcde/qwaf037. Dataset: https://doi.org/10.17632/6tdthsjgfc.1

Licensed **CC BY-NC 4.0**: use with credit, **non-commercial only**. Replace these with our own photos
before any commercial use.

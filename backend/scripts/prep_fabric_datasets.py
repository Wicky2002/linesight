"""Sort two public fabric-defect datasets into train_anomaly.py's layout: <set>/good/ and <set>/bad/<type>/.

    python scripts/prep_fabric_datasets.py <unpacked> <prepared>

<unpacked> holds:
    aitex/Defect_images, aitex/NODefect_images, aitex/Mask_images   from https://www.aitex.es/afid/
    mvtec/carpet                                                     carpet.tar.xz from MVTec AD
Keep both outside the repo: neither licence allows putting the images in it.

AITEX strips (256 x 4096) are cut into 16 tiles of 256 x 256, because the model shrinks each photo to
128 x 128 and a whole strip would lose its defects. Every tile of a defect-free strip is a good piece.
Each defect image gives one bad piece: the tile holding most of its defect mask. AITEX fabrics 00 to 04
and 06 are used (05 and 08 have one defect image each). MVTec carpet: train/good and test/good are good pieces,
test/<defect> are bad ones. Then run train_anomaly.py and eval_anomaly_thresholds.py on each set.
"""

import os
import shutil
import stat
import sys
from pathlib import Path

import cv2

TILE = 256


def _fresh(folder: Path) -> None:
    if folder.parent.exists():
        # MVTec files unpack read-only: make each writable before deleting it.
        shutil.rmtree(folder.parent, onexc=lambda fn, path, _: (os.chmod(path, stat.S_IWRITE), fn(path)))
    folder.mkdir(parents=True)


def aitex(src_root: Path, out_root: Path, fabric: str) -> None:
    dst = out_root / f"aitex-fabric-{fabric}"
    _fresh(dst / "good")
    n_good = 0
    for p in sorted((src_root / "aitex" / "NODefect_images").glob(f"*/*_000_{fabric}.png")):
        img = cv2.imread(str(p))
        for i in range(img.shape[1] // TILE):
            cv2.imwrite(str(dst / "good" / f"{p.stem}_t{i:02d}.png"), img[:, i * TILE : (i + 1) * TILE])
            n_good += 1
    n_bad = {}
    for p in sorted((src_root / "aitex" / "Defect_images").glob(f"*_{fabric}.png")):
        code = p.stem.split("_")[1]
        mask = cv2.imread(str(src_root / "aitex" / "Mask_images" / f"{p.stem}_mask.png"), cv2.IMREAD_GRAYSCALE)
        if mask is None:
            continue
        img = cv2.imread(str(p))
        out = dst / "bad" / code
        out.mkdir(parents=True, exist_ok=True)
        # One tile per defect image: the one holding most of the defect.
        px = [(mask[:, i * TILE : (i + 1) * TILE] > 0).sum() for i in range(img.shape[1] // TILE)]
        i = max(range(len(px)), key=px.__getitem__)
        if px[i] > 0:
            cv2.imwrite(str(out / f"{p.stem}_t{i:02d}.png"), img[:, i * TILE : (i + 1) * TILE])
            n_bad[code] = n_bad.get(code, 0) + 1
    print(f"aitex fabric {fabric}: good tiles {n_good}, bad tiles {sum(n_bad.values())}", dict(sorted(n_bad.items())))


def mvtec(src_root: Path, out_root: Path, name: str) -> None:
    src = src_root / "mvtec" / name
    dst = out_root / f"mvtec-{name}"
    _fresh(dst / "good")
    for split in ("train", "test"):
        for p in (src / split / "good").glob("*.png"):
            shutil.copyfile(p, dst / "good" / f"{split}_{p.name}")
    counts = {}
    for d in sorted((src / "test").iterdir()):
        if d.is_dir() and d.name != "good":
            (dst / "bad" / d.name).mkdir(parents=True)
            for p in d.glob("*.png"):
                shutil.copyfile(p, dst / "bad" / d.name / p.name)
            counts[d.name] = len(list(d.glob("*.png")))
    print(f"mvtec {name}: good {len(list((dst / 'good').glob('*.png')))}, bad {counts}")


def main() -> None:
    unpacked, prepared = Path(sys.argv[1]), Path(sys.argv[2])
    for fabric in ("00", "01", "02", "03", "04", "06"):
        aitex(unpacked, prepared, fabric)
    mvtec(unpacked, prepared, "carpet")


if __name__ == "__main__":
    main()

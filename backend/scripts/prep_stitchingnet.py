"""Lay out StitchingNet (Mendeley Data 10.17632/6tdthsjgfc.1) the way the eval scripts read sets.

    python scripts/prep_stitchingnet.py <unpacked StitchingNet folder> <prepared folder> [fabric letters, default A C]

For each fabric, writes <prepared>/stitch-<fabric>/good/*.jpg (the "0. Normal" class) and
<prepared>/stitch-<fabric>/bad/<defect>/*.jpg (the other ten classes). Files are copied, not moved.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path


def slug(name: str) -> str:
    """'4. Crooked seam' -> 'crooked-seam'; 'A. Cotton-Poly' -> 'cotton-poly'."""
    return re.sub(r"[^a-z0-9]+", "-", name.split(". ", 1)[-1].lower()).strip("-")


def main() -> None:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    letters = sys.argv[3:] or ["A", "C"]
    for fabric in sorted(p for p in src.iterdir() if p.is_dir() and p.name[0] in letters):
        out = dst / f"stitch-{slug(fabric.name)}"
        if out.exists():
            shutil.rmtree(out)
        for cls in sorted(p for p in fabric.iterdir() if p.is_dir()):
            target = out / "good" if cls.name.startswith("0.") else out / "bad" / slug(cls.name)
            target.mkdir(parents=True, exist_ok=True)
            for f in cls.glob("*.jpg"):
                shutil.copyfile(f, target / f.name)
        n_good = len(list((out / "good").glob("*.jpg")))
        n_bad = len(list((out / "bad").rglob("*.jpg")))
        print(f"{out.name}: {n_good} good, {n_bad} defective")


if __name__ == "__main__":
    main()

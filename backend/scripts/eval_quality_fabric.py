"""Run the real quality check (Gemini, golden sample vs piece) on public fabric photos and score it.

    python scripts/eval_quality_fabric.py <prepared> <unpacked> <out.jsonl> [--per-set-bad 10] [--per-set-good 5]

<prepared> is the output of prep_fabric_datasets.py; <unpacked> holds the original masks (to check that a box
lands on the real defect). Each set gets one good photo as the golden sample; the photos checked are a fixed
random pick (seed 7), spread across defect types. One Gemini call per photo, written to <out.jsonl> as it goes,
so a stopped run keeps its results. Calls Gemini with the key and model in .env.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.quality.check import check_piece  # noqa: E402

SETS = ("aitex-fabric-02", "aitex-fabric-03", "mvtec-carpet")
TILE = 256


def photos_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))


def mask_for(unpacked: Path, set_name: str, photo: Path) -> np.ndarray | None:
    """The defect mask cropped the same way as the photo, or None (sets without masks)."""
    if set_name.startswith("stitch"):
        return None
    if set_name.startswith("aitex"):
        stem, tile = photo.stem.rsplit("_t", 1)
        m = cv2.imread(str(unpacked / "aitex" / "Mask_images" / f"{stem}_mask.png"), cv2.IMREAD_GRAYSCALE)
        return None if m is None else m[:, int(tile) * TILE : (int(tile) + 1) * TILE]
    kind = photo.parent.name
    return cv2.imread(
        str(unpacked / "mvtec" / "carpet" / "ground_truth" / kind / f"{photo.stem}_mask.png"), cv2.IMREAD_GRAYSCALE
    )


def box_hits(box: list[int], mask: np.ndarray) -> bool:
    """True if the 0-1000 box overlaps any defect pixel."""
    if len(box) != 4:
        return False
    h, w = mask.shape
    y0, x0, y1, x1 = box
    y0, y1 = sorted((int(y0 * h / 1000), int(y1 * h / 1000)))
    x0, x1 = sorted((int(x0 * w / 1000), int(x1 * w / 1000)))
    return bool((mask[y0 : y1 + 1, x0 : x1 + 1] > 0).any())


def pick(set_dir: Path, n_bad: int, n_good: int, rng: random.Random) -> tuple[Path, list[tuple[str, Path]]]:
    good = photos_in(set_dir / "good")
    rng.shuffle(good)
    golden, good_checked = good[0], good[1 : 1 + n_good]
    by_type = {d.name: photos_in(d) for d in sorted((set_dir / "bad").iterdir()) if d.is_dir()}
    for photos in by_type.values():
        rng.shuffle(photos)
    bad: list[Path] = []
    while len(bad) < n_bad and any(by_type.values()):  # round-robin so every defect type is represented
        for photos in by_type.values():
            if photos and len(bad) < n_bad:
                bad.append(photos.pop())
    return golden, [("good", p) for p in good_checked] + [("bad", p) for p in bad]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("prepared", type=Path)
    ap.add_argument("unpacked", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--per-set-bad", type=int, default=10)
    ap.add_argument("--per-set-good", type=int, default=5)
    ap.add_argument("--sets", nargs="+", default=list(SETS))
    args = ap.parse_args()
    rng = random.Random(7)
    done = set()
    if args.out.exists():
        done = {json.loads(line)["photo"] for line in args.out.read_text(encoding="utf-8").splitlines() if line}
    errors_in_a_row = 0
    with args.out.open("a", encoding="utf-8") as out:
        for set_name in args.sets:
            golden, photos = pick(args.prepared / set_name, args.per_set_bad, args.per_set_good, rng)
            golden_bytes = golden.read_bytes()
            golden_mime = "image/png" if golden.suffix == ".png" else "image/jpeg"
            for truth, photo in photos:
                key = f"{set_name}/{photo.relative_to(args.prepared / set_name).as_posix()}"
                if key in done:
                    continue
                row = {"set": set_name, "photo": key, "truth": truth, "golden": golden.name}
                if truth == "bad":
                    row["defect_type"] = photo.parent.name
                t = time.monotonic()
                try:
                    mime = "image/png" if photo.suffix == ".png" else "image/jpeg"
                    r = check_piece(photo.read_bytes(), mime, golden_bytes, golden_mime, [])
                    errors_in_a_row = 0
                except Exception as e:  # noqa: BLE001 - record and go on
                    errors_in_a_row += 1
                    row |= {"error": f"{type(e).__name__}: {str(e)[:200]}", "seconds": round(time.monotonic() - t, 1)}
                    out.write(json.dumps(row) + "\n")
                    out.flush()
                    print(key, "ERROR", row["error"], flush=True)
                    if errors_in_a_row >= 3:
                        print("Three errors in a row: stopping (quota or network).", flush=True)
                        return
                    continue
                row |= {
                    "result": r.result,
                    "confidence": r.confidence,
                    "defects": [d.type for d in r.defects],
                    "boxes": [d.box_2d for d in r.defects],
                    "reasons": r.reasons,
                    "seconds": round(time.monotonic() - t, 1),
                }
                if truth == "bad" and r.defects:
                    mask = mask_for(args.unpacked, set_name, photo)
                    row["box_on_defect"] = None if mask is None else any(box_hits(b, mask) for b in row["boxes"])
                out.write(json.dumps(row) + "\n")
                out.flush()
                print(key, truth, "->", r.result, row.get("box_on_defect", ""), f"{row['seconds']}s", flush=True)


if __name__ == "__main__":
    main()

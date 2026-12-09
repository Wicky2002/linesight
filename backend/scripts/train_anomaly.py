"""Train the anomaly model on photos of good pieces and measure it on held-out good and bad ones.

    python scripts/train_anomaly.py samples/photos/anomaly/ST-1042-front [--style ST-1042] [--out model.json]
    python scripts/train_anomaly.py --synthetic        # the made-up pieces from the tests, to see the format

The folder holds:
    good/            photos of good pieces (50+ is best), same view, same station, same light
    bad/<type>/      photos of defective pieces, one folder per defect type (stain, hole, ...): test only
A fifth of good/ is kept out of training and used, with bad/, to measure the model. Writes
docs/results/anomaly.md (or the --report path). Upload the model with the Quality page or
POST /quality/models.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.quality import anomaly  # noqa: E402

PHOTO = {".jpg", ".jpeg", ".png", ".webp"}


def _read(folder: Path) -> list[np.ndarray]:
    images = []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() in PHOTO:
            img = cv2.imread(str(p))
            if img is not None:
                images.append(img)
    return images


def _load(folder: Path) -> tuple[list[np.ndarray], dict[str, list[np.ndarray]]]:
    good = _read(folder / "good")
    bad = (
        {d.name: _read(d) for d in sorted((folder / "bad").glob("*")) if d.is_dir()}
        if (folder / "bad").exists()
        else {}
    )
    return good, bad


def _synthetic() -> tuple[list[np.ndarray], dict[str, list[np.ndarray]]]:
    sys.path.insert(0, str(ROOT))
    from tests.synthetic_pieces import piece

    return [piece(i) for i in range(60)], {
        d: [piece(500 + i, d) for i in range(15)] for d in ("stain", "hole", "missing_pocket")
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--style", default="ST-1042")
    ap.add_argument("--view", default="front")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--report", default=str(ROOT.parent / "docs" / "results" / "anomaly.md"))
    args = ap.parse_args()
    if not args.synthetic and not args.folder:
        ap.error("give a folder, or --synthetic")
    good, bad = _synthetic() if args.synthetic else _load(Path(args.folder))
    rng = np.random.default_rng(1)
    order = rng.permutation(len(good))
    n_test = max(1, len(good) // 5)
    test_good = [good[i] for i in order[:n_test]]
    model = anomaly.train([good[i] for i in order[n_test:]], args.style, args.view)

    false_alarms = sum(anomaly.score(model, im).flagged for im in test_good)
    rows = []
    caught_all = total_bad = 0
    for kind, images in bad.items():
        caught = sum(anomaly.score(model, im).flagged for im in images)
        caught_all += caught
        total_bad += len(images)
        rows.append(
            f"| {kind} | {len(images)} | {caught} | {caught / len(images):.0%} |"
            if images
            else f"| {kind} | 0 | - | - |"
        )
    source = "SYNTHETIC pieces from tests/synthetic_pieces.py: not real photos" if args.synthetic else args.folder
    lines = [
        "# Anomaly model results",
        "",
        f"Data: {source}. Style {args.style}, view {args.view}.",
        f"Trained on {len(good) - n_test} good photos; tested on {n_test} held-out good photos"
        + (f" and {total_bad} defective ones." if total_bad else " (no defective photos given)."),
        "",
        f"- False alarms on good pieces: {false_alarms} of {n_test} ({false_alarms / n_test:.0%})",
    ]
    if total_bad:
        lines += [
            f"- Defective pieces caught: {caught_all} of {total_bad} ({caught_all / total_bad:.0%})",
            "",
            "| Defect | Pieces | Caught | Recall |",
            "|---|---|---|---|",
            *rows,
        ]
    lines += [
        "",
        f"Threshold {model.threshold:.3f}; memory bank {model.bank.shape[0]} patches; model size "
        f"{len(json.dumps(model.to_doc())) // 1024} KB.",
        "",
        "Re-run with real photos: `python scripts/train_anomaly.py <folder>` (see the script for the layout).",
    ]
    Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    if args.out:
        Path(args.out).write_text(json.dumps(model.to_doc()), encoding="utf-8")


if __name__ == "__main__":
    main()

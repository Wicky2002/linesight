"""A style for showing the anomaly model on real stitches: "Denim seam close-up" (ST-3001).

    python backend/scripts/demo_seam.py train <prepared>/stitch-denim-poly <out folder>
    python backend/scripts/demo_seam.py add <out folder>/model.json --dry-run    # says what it would write
    python backend/scripts/demo_seam.py add <out folder>/model.json              # writes to the project in .env

`train` learns from the good seams of StitchingNet's denim (lay it out with prep_stitchingnet.py), holds a
fifth of them back, measures the model on those and on every defective photo, and writes model.json and
report.json. `add` writes three documents, the style, its one operation and the model, plus an audit entry.
It changes no other style; running it again replaces the same three.

StitchingNet (doi:10.17632/6tdthsjgfc.1) is CC BY-NC 4.0: credit it, non-commercial use only. Keep the photos
and model.json, which is made from them, out of the repo.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app import audit  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import Store, now_iso  # noqa: E402
from app.quality import anomaly, screening  # noqa: E402

STYLE = {
    "id": "ST-3001",
    "name": "Denim seam close-up (public photos)",
    "buyer": "Demo only",
    "sizes": [],  # a seam, not a garment: nothing to measure
    "size_chart": {},
    "golden_sample_image": None,
}
OPERATION = {
    "id": "op-31",
    "style_id": STYLE["id"],
    "sequence": 1,
    "name": "Denim seam",
    "machine": "single needle",
    "smv": 0.40,
}
# Already in samples/photos/quality: kept out of training so the model has never seen them.
SAMPLES = {"C_00_161", "C_00_150"}

WORKERS = 4


def split(names: list[str]) -> tuple[list[str], list[str]]:
    """(train, held out): a fixed random fifth, and always the repo's sample photos, is held out."""
    order = [names[i] for i in np.random.default_rng(1).permutation(len(names))]
    held = [n for n in order if n in SAMPLES]
    held += [n for n in order if n not in SAMPLES][: max(1, len(names) // 5) - len(held)]
    return [n for n in order if n not in held], held


def train(folder: Path, out: Path) -> None:
    good = {p.stem: p for p in sorted((folder / "good").glob("*.jpg"))}
    train_names, held = split(list(good))
    print(f"Training on {len(train_names)} good seams ...", flush=True)
    model = anomaly.train([cv2.imread(str(good[n])) for n in train_names], STYLE["id"])
    if not model.network:
        raise SystemExit("The network weights are missing: this would train a model without the server's check.")
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.json").write_text(json.dumps(model.to_doc()), encoding="utf-8")
    print(f"Wrote {out / 'model.json'}. Measuring it ...", flush=True)

    kinds = {"good": [good[n] for n in sorted(held)]}
    kinds |= {d.name: sorted(d.glob("*.jpg")) for d in sorted((folder / "bad").iterdir()) if d.is_dir()}
    photos = [p for paths in kinds.values() for p in paths]
    with ProcessPoolExecutor(WORKERS, initializer=_load, initargs=(out / "model.json",)) as pool:
        ratios = dict(zip(photos, pool.map(_ratio, photos, chunksize=8), strict=True))
    report = {kind: {p.stem: ratios[p] for p in paths} for kind, paths in kinds.items()}
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("Flagged:")
    for kind, rows in report.items():
        print(f"{sum(r > 1 for r in rows.values()):4} of {len(rows):3}  {kind}")


_model: anomaly.Model | None = None  # one per worker process


def _load(path: Path) -> None:
    global _model
    cv2.setNumThreads(1)  # the workers already share out the cores
    _model = anomaly.Model.from_doc(json.loads(path.read_text(encoding="utf-8")))  # as stored, rounding included


def _ratio(photo: Path) -> float:
    """Score / threshold: above 1 is flagged."""
    found = anomaly.score(_model, cv2.imread(str(photo)))
    return round(found.score / found.threshold, 3)


def add(store: Store, model_doc: dict[str, Any]) -> list[str]:
    """Write the style, its operation and its model. Returns what was written."""
    if model_doc["style_id"] != STYLE["id"] or not model_doc.get("network"):
        raise ValueError(f"Not a full {STYLE['id']} model: make it with `demo_seam.py train`")
    for collection, doc in (("styles", STYLE), ("operations", OPERATION)):
        there = store.get(collection, doc["id"])
        if there and there.get("name") != doc["name"]:
            raise ValueError(f"{collection}/{doc['id']} is already something else: {there.get('name')}")
    model_id = screening.model_id(STYLE["id"], model_doc["view"])
    # The model first: the style only shows up in the app once it can be checked.
    trained = {"trained_by": "script:demo_seam", "trained_at": now_iso()}
    store.set("anomaly_models", model_id, {**model_doc, **trained})
    store.set("operations", OPERATION["id"], OPERATION)
    store.set("styles", STYLE["id"], {**STYLE, "created_at": now_iso()})
    audit.record(
        store,
        actor="script:demo_seam",
        action="quality.model_trained",
        target=model_id,
        details={
            "photos": model_doc["trained_on"],
            "threshold": model_doc["threshold"],
            "source": "StitchingNet denim, CC BY-NC 4.0",
        },
    )
    return [f"anomaly_models/{model_id}", f"operations/{OPERATION['id']}", f"styles/{STYLE['id']}"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("train")
    p.add_argument("folder", type=Path)
    p.add_argument("out", type=Path)
    p = commands.add_parser("add")
    p.add_argument("model", type=Path)
    p.add_argument("--dry-run", action="store_true", help="check against an empty in-memory store, write nothing")
    args = parser.parse_args()
    if args.command == "train":
        train(args.folder, args.out)
        return 0

    from app.db import FirestoreStore, MemoryStore

    doc = json.loads(args.model.read_text(encoding="utf-8"))
    if not args.dry_run and not settings.firebase_project_id:
        print("FIREBASE_PROJECT_ID is not set in .env.", file=sys.stderr)
        return 2
    store = MemoryStore() if args.dry_run else FirestoreStore(settings.firebase_project_id)
    where = "Would write" if args.dry_run else f"Wrote to '{settings.firebase_project_id}'"
    for path in add(store, doc):
        print(f"{where}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

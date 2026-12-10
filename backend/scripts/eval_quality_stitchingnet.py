"""Run the real quality check (Gemini, golden sample vs piece) on StitchingNet seam photos and score it.

    python scripts/eval_quality_stitchingnet.py <StitchingNet folder> <out.csv> [--fabrics A,B] [--workers 4]

StitchingNet (https://doi.org/10.17632/6tdthsjgfc.1, CC BY-NC 4.0) has one folder per fabric, each with
"0. Normal" and ten defect folders. Per fabric, with a fixed random pick (seed 7): one normal photo is the
golden sample, 3 other normals and 1 photo of each defect type are checked. One Gemini call per photo, with
the key and QUALITY_MODEL in .env. Results go to <out.csv>, and a summary per defect type is printed.
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.quality.check import check_piece  # noqa: E402
from app.seed_data import build  # noqa: E402

FIELDS = ["fabric", "kind", "golden", "piece", "result", "confidence", "defects", "reasons", "seconds"]


def plan(root: Path, fabrics: set[str] | None) -> list[tuple[str, str, Path, Path]]:
    rng = random.Random(7)
    jobs = []
    for fabric in sorted(p for p in root.iterdir() if p.is_dir()):
        folders = {int(p.name.split(".")[0]): p for p in fabric.iterdir() if p.is_dir()}
        picks = rng.sample(sorted(folders[0].glob("*.jpg")), 4)
        fabric_jobs = [(fabric.name, "0. Normal", picks[0], n) for n in picks[1:]]
        for k in sorted(folders):
            if k:
                fabric_jobs.append(
                    (fabric.name, folders[k].name, picks[0], rng.choice(sorted(folders[k].glob("*.jpg"))))
                )
        if fabrics is None or fabric.name[0] in fabrics:
            jobs += fabric_jobs
    return jobs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--fabrics", help="fabric letters, e.g. A,B (default: all)")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    ops = build()["operations"]
    jobs = plan(args.root, set(args.fabrics.split(",")) if args.fabrics else None)
    print(f"model={settings.quality_model or settings.gemini_model} photos={len(jobs)}", flush=True)

    def run(job):
        fabric, kind, golden, piece = job
        t = time.time()
        try:
            r = check_piece(piece.read_bytes(), "image/jpeg", golden.read_bytes(), "image/jpeg", ops)
            row = {
                "result": r.result,
                "confidence": round(r.confidence, 2),
                "defects": "; ".join(f"{d.type}/{d.severity}" for d in r.defects),
                "reasons": "; ".join(r.reasons),
            }
        except Exception as exc:  # noqa: BLE001 - record and keep going
            row = {"result": "error", "confidence": "", "defects": "", "reasons": str(exc)[:200]}
        row.update(fabric=fabric, kind=kind, golden=golden.name, piece=piece.name, seconds=round(time.time() - t, 1))
        print(f"{piece.name:14} {kind[:26]:26} {row['result']:14} {row['defects']}", flush=True)
        return row

    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(run, jobs))

    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    by_kind: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_kind[r["kind"]][r["result"]] += 1
    print("\nkind                        pass fail by_hand error")
    for kind in sorted(by_kind, key=lambda k: int(k.split(".")[0])):
        c = by_kind[kind]
        print(f"{kind[:26]:26} {c['pass']:5} {c['fail']:4} {c['check_by_hand']:8} {c['error']:5}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

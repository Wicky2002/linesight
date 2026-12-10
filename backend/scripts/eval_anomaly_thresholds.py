"""Same split and training as train_anomaly.py, then how well the raw scores separate good from bad.

    python scripts/eval_anomaly_thresholds.py <set folder> [<set folder> ...]

Prints AUROC and, at three thresholds (the model's own, the same without its 25% margin, and the one
that allows 5% false alarms), how many good pieces are flagged and how many defective ones are caught.
"""

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from train_anomaly import _load  # noqa: E402

from app.quality import anomaly  # noqa: E402


def auroc(neg: list[float], pos: list[float]) -> float:
    """Chance a random defective piece scores above a random good one (ties count half)."""
    n, p = np.array(neg), np.array(pos)
    above = (p[:, None] > n[None, :]).sum() + 0.5 * (p[:, None] == n[None, :]).sum()
    return float(above / (len(n) * len(p)))


def main() -> None:
    for folder in sys.argv[1:]:
        good, bad = _load(Path(folder))
        order = np.random.default_rng(1).permutation(len(good))
        n_test = max(1, len(good) // 5)
        model = anomaly.train([good[i] for i in order[n_test:]], folder, "fabric")
        neg = [anomaly.score(model, good[i]).score for i in order[:n_test]]
        pos = [anomaly.score(model, im).score for images in bad.values() for im in images]
        thresholds = (
            ("current (max good x1.25)", model.threshold),
            ("no margin (max good)", model.threshold / 1.25),
            ("5% false alarms", float(np.quantile(neg, 0.95))),
        )
        print(f"== {folder}: AUROC {auroc(neg, pos):.3f}  (good {len(neg)}, bad {len(pos)})")
        for name, t in thresholds:
            fa = sum(s > t for s in neg)
            caught = sum(s > t for s in pos)
            print(
                f"   {name:26} false alarms {fa}/{len(neg)} ({fa / len(neg):.0%})"
                f"  caught {caught}/{len(pos)} ({caught / len(pos):.0%})"
            )


if __name__ == "__main__":
    main()

"""Same split and training as train_anomaly.py, then how well the raw scores separate good from bad.

    python scripts/eval_anomaly_thresholds.py <set folder> [<set folder> ...]

Prints AUROC and, at two thresholds (the model's own, and the one
that allows 5% false alarms), how many good pieces are flagged and how many defective ones are caught:
for the position check alone (the whole model before the detail check existed), the detail check, and both.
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


def _worst(model: anomaly.Model, image: np.ndarray) -> tuple[float, float, float]:
    """The photo's score as a share of the threshold: position check, detail check, both together."""
    position, detail = (float(r.max()) for r in anomaly.ratios(model, image))
    return position, detail, max(position, detail)


def main() -> None:
    for folder in sys.argv[1:]:
        good, bad = _load(Path(folder))
        order = np.random.default_rng(1).permutation(len(good))
        n_test = max(1, len(good) // 5)
        model = anomaly.train([good[i] for i in order[n_test:]], folder, "fabric")
        good_scores = [_worst(model, good[i]) for i in order[:n_test]]
        bad_scores = {k: [_worst(model, im) for im in v] for k, v in bad.items()}
        for col, label in enumerate(("position check only", "detail check only", "both checks")):
            neg = [s[col] for s in good_scores]
            pos = [s[col] for v in bad_scores.values() for s in v]
            print(f"== {folder}, {label}: AUROC {auroc(neg, pos):.3f}  (good {len(neg)}, bad {len(pos)})")
            for name, t in (("own threshold", 1.0), ("5% false alarms", float(np.quantile(neg, 0.95)))):
                fa = sum(s > t for s in neg)
                caught = sum(s > t for s in pos)
                print(
                    f"   {name:16} false alarms {fa}/{len(neg)} ({fa / len(neg):.0%})"
                    f"  caught {caught}/{len(pos)} ({caught / len(pos):.0%})"
                )
            types = ", ".join(f"{k} {sum(s[col] > 1 for s in v)}/{len(v)}" for k, v in bad_scores.items())
            print("   caught by type:", types, flush=True)


if __name__ == "__main__":
    main()

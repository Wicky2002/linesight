"""The anomaly model and Gemini, working together, and measured on the inspectors' own labels.

Order of work for a piece, when the style has an anomaly model:
1. The anomaly model scores the photo (fast, free, works offline).
2. Nothing unusual, and the model has PROVED it catches defects (recall >= SKIP_RECALL on at least
   SKIP_MIN_DEFECTS labelled defective pieces): pass, no Gemini call.
3. Something unusual: Gemini looks at that area, zoomed in, next to the same area of the golden
   sample, and names the defect, its severity and the step that caused it.
4. Gemini sees nothing where the model flagged: the piece goes to a person, unless the model's
   measured precision is poor (it cries wolf), in which case its flag is only a note.

Every inspection an inspector confirms or corrects becomes a label. scores() measures both
sources on those labels, overall and per defect type, and names the better one for each type.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from app.db import Doc, Store

SKIP_RECALL = 0.95
SKIP_MIN_DEFECTS = 20
MIN_PRECISION = 0.5  # below this (with enough labels) a model flag is only a note
MIN_LABELS_FOR_CHOICE = 5


def model_id(style_id: str, view: str = "front") -> str:
    return f"{style_id}-{view}"


def truth(ins: Doc) -> tuple[str, set[str]] | None:
    """(pass|fail, defect types) the inspector settled on, or None if not reviewed."""
    review = ins.get("review")
    if not review:
        return None
    return review["true_result"], set(review.get("true_defects") or [])


def _gemini_said(ins: Doc) -> tuple[str, set[str]] | None:
    g = ins.get("gemini")
    if g is None and ins.get("source") == "ai":  # inspections from before the anomaly model
        g = {"result": ins.get("result"), "defects": [d["type"] for d in ins.get("defects", [])]}
    if not g or g.get("result") not in ("pass", "fail"):
        return None
    return g["result"], set(g.get("defects") or [])


def _anomaly_said(ins: Doc) -> str | None:
    a = ins.get("anomaly")
    return None if a is None else ("fail" if a.get("flagged") else "pass")


def _rates(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    r = {k: (round(v, 3) if v is not None else None) for k, v in (("precision", precision), ("recall", recall))}
    return {**r, "f1": round(f1, 3) if f1 is not None else None, "tp": tp, "fp": fp, "fn": fn}


def scores(store: Store, style_id: str | None = None) -> dict[str, Any]:
    labelled = [
        i for i in store.query("inspections") if i.get("review") and (style_id is None or i.get("style_id") == style_id)
    ]
    overall: dict[str, list[int]] = {"gemini": [0, 0, 0], "anomaly": [0, 0, 0]}
    per_type: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"gemini": [0, 0], "anomaly": [0, 0]})
    for ins in labelled:
        t_result, t_types = truth(ins)  # type: ignore[misc]
        for source, said in (("gemini", _gemini_said(ins)), ("anomaly", _anomaly_said(ins))):
            if said is None:
                continue
            s_result = said[0] if isinstance(said, tuple) else said
            c = overall[source]
            if s_result == "fail" and t_result == "fail":
                c[0] += 1
            elif s_result == "fail":
                c[1] += 1
            elif t_result == "fail":
                c[2] += 1
            for kind in t_types:  # per type: did this source catch the pieces that had it?
                caught = (
                    kind in said[1] if isinstance(said, tuple) else said == "fail"
                )  # the model cannot name types: any flag counts
                per_type[kind][source][0 if caught else 1] += 1
    types = {}
    for kind, by in sorted(per_type.items()):
        row = {}
        for source, (hit, miss) in by.items():
            n = hit + miss
            row[source] = {"recall": round(hit / n, 3) if n else None, "pieces": n}
        g, a = row["gemini"], row["anomaly"]
        if min(g["pieces"], a["pieces"]) >= MIN_LABELS_FOR_CHOICE and (a["recall"] or 0) > (g["recall"] or 0):
            row["use"] = "anomaly"
        else:
            row["use"] = "gemini"  # names the defect and the step; the default until shown otherwise
        types[kind] = row
    a = _rates(*overall["anomaly"])
    defects_seen = a["tp"] + a["fn"]
    return {
        "style_id": style_id,
        "labelled": len(labelled),
        "gemini": _rates(*overall["gemini"]),
        "anomaly": a,
        "by_defect": types,
        "skip_gemini_when_normal": bool(defects_seen >= SKIP_MIN_DEFECTS and (a["recall"] or 0) >= SKIP_RECALL),
        "anomaly_flags_are_notes": bool(
            a["tp"] + a["fp"] >= SKIP_MIN_DEFECTS and a["precision"] is not None and a["precision"] < MIN_PRECISION
        ),
        "rule": (
            f"The anomaly model may pass pieces on its own once it has caught at least {SKIP_RECALL:.0%} of "
            f"{SKIP_MIN_DEFECTS}+ defective pieces the inspectors confirmed."
        ),
    }

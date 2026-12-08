"""Defect check entry point used by measurement (and later by /quality/check)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import numpy as np

Status = Literal["pass", "fail", "check_by_hand", "skipped"]


@dataclass
class DefectResult:
    status: Status
    defects: list[dict[str, Any]] = field(default_factory=list)
    likely_operation: str | None = None
    confidence: float | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_defects(
    image_bgr: np.ndarray | None = None,
    *,
    golden_bgr: np.ndarray | None = None,
    style_id: str | None = None,
) -> DefectResult:
    """Run inline defect check.

    Tries the real quality implementation when teammates land #6; otherwise
    returns ``skipped`` so measurement can still finish a batch.
    """
    try:
        from app.quality.inline import check_inline  # type: ignore[attr-defined]
    except ImportError:
        _ = (image_bgr, golden_bgr, style_id)  # reserved for the real path
        return DefectResult(
            status="skipped",
            message="Quality module not available yet; defect check skipped",
        )
    return check_inline(image_bgr, golden_bgr=golden_bgr, style_id=style_id)

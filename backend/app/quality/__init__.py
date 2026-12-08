"""Inline quality / defect check.

Owned by the quality module (#6). Measurement reuses ``check_defects`` when the
real implementation lands; until then this stub returns a skipped result so
``/measurement/check`` stays usable.
"""

from app.quality.check import DefectResult, check_defects

__all__ = ["DefectResult", "check_defects"]

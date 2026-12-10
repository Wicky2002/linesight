"""Unit tests for the StitchingNet dataset preparation script."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("prep_stitchingnet", ROOT / "backend/scripts/prep_stitchingnet.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("4. Crooked seam", "crooked-seam"),
        ("A. Cotton-Poly", "cotton-poly"),
        ("0. Normal", "normal"),
        ("No prefix here", "no-prefix-here"),
        ("10. Extra  spaces & punctuation!", "extra-spaces-punctuation"),
    ],
)
def test_slug(script, name: str, expected: str) -> None:
    assert script.slug(name) == expected

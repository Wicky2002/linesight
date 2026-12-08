"""Generate the printable ArUco measuring mat (PDF + layout JSON).

Usage (from repo root, with the backend venv active):

    python backend/scripts/generate_mat.py

Writes:
  samples/mat/layout.json
  samples/mat/mat.png
  samples/mat/mat.pdf
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2

# Allow `python backend/scripts/generate_mat.py` from the repo root
_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.measurement.mat import DEFAULT_LAYOUT, render_mat_bgr, save_layout  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "samples" / "mat"
DPI = 150


def _bgr_to_pdf(bgr, pdf_path: Path) -> None:
    """Save a BGR image as a single-page PDF via Pillow."""
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover
        raise SystemExit("Pillow is required to write mat.pdf. Install with: pip install pillow") from exc

    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    image = Image.fromarray(rgb)
    # Physical A3 landscape page size so print scale is correct
    image.save(pdf_path, "PDF", resolution=float(DPI))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    layout = DEFAULT_LAYOUT
    save_layout(layout, OUT_DIR / "layout.json")

    mat = render_mat_bgr(layout, dpi=DPI)
    png_path = OUT_DIR / "mat.png"
    pdf_path = OUT_DIR / "mat.pdf"
    cv2.imwrite(str(png_path), mat)
    _bgr_to_pdf(mat, pdf_path)

    print(f"Wrote {OUT_DIR / 'layout.json'}")
    print(f"Wrote {png_path} ({mat.shape[1]}x{mat.shape[0]} @ {DPI} dpi)")
    print(f"Wrote {pdf_path}")
    print(
        f"Paper {layout.paper_width_cm}×{layout.paper_height_cm} cm, "
        f"markers {list(layout.marker_ids)}, size {layout.marker_size_cm} cm"
    )


if __name__ == "__main__":
    main()

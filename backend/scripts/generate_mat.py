"""Generate the printable ArUco measuring mat: 4 A4 pages + a preview + the layout JSON.

Usage (from repo root, with the backend venv active):

    python backend/scripts/generate_mat.py

Writes:
  samples/mat/layout.json      marker positions in cm (what the backend uses)
  samples/mat/mat.pdf          4 A4 portrait pages, one corner sheet each; print at 100%
  samples/mat/mat-preview.png  the whole 100 × 90 cm rectangle, small, for the README

Each page is cut from one render of the whole rectangle, so the markers sit exactly where
layout.json says once the sheets are taped at the rectangle's corners.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2

# Allow `python backend/scripts/generate_mat.py` from the repo root
_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.measurement.mat import DEFAULT_LAYOUT, render_mat_bgr, save_layout, sheet_regions_cm  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "samples" / "mat"
DPI = 150
CORNERS = {0: "TOP-LEFT", 1: "TOP-RIGHT", 2: "BOTTOM-RIGHT", 3: "BOTTOM-LEFT"}


def _label(page, lines: list[str], y_cm: float, px_per_cm: float) -> None:
    y = int(y_cm * px_per_cm)
    for text in lines:
        cv2.putText(page, text, (int(1.0 * px_per_cm), y), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2, cv2.LINE_AA)
        y += int(0.9 * px_per_cm)


def main() -> None:
    from PIL import Image

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    layout = DEFAULT_LAYOUT
    save_layout(layout, OUT_DIR / "layout.json")

    px_per_cm = DPI / 2.54
    full = render_mat_bgr(layout, dpi=DPI)
    w, h = layout.paper_width_cm, layout.paper_height_cm
    diagonal = (w**2 + h**2) ** 0.5
    pages = []
    for marker_id, (x0, y0, x1, y1) in sheet_regions_cm(layout).items():
        page = full[
            int(round(y0 * px_per_cm)) : int(round(y1 * px_per_cm)),
            int(round(x0 * px_per_cm)) : int(round(x1 * px_per_cm)),
        ].copy()
        top = marker_id in (0, 1)
        _label(
            page,
            [
                f"LineSight mat - marker {marker_id} - {CORNERS[marker_id]} corner",
                f"Print at 100%. This sheet's {CORNERS[marker_id].lower()} corner goes on the",
                f"{CORNERS[marker_id].lower()} corner of a {w:.0f} x {h:.0f} cm rectangle.",
                f"Check both diagonals measure {diagonal:.1f} cm, then tape it down.",
            ],
            18.5 if top else 2.0,
            px_per_cm,
        )
        pages.append(Image.fromarray(cv2.cvtColor(page, cv2.COLOR_BGR2RGB)))
    pdf_path = OUT_DIR / "mat.pdf"
    pages[0].save(pdf_path, "PDF", resolution=float(DPI), save_all=True, append_images=pages[1:])

    preview = render_mat_bgr(layout, dpi=20)
    cv2.rectangle(preview, (0, 0), (preview.shape[1] - 1, preview.shape[0] - 1), (160, 160, 160), 2)
    cv2.imwrite(str(OUT_DIR / "mat-preview.png"), preview)

    print(f"Wrote {OUT_DIR / 'layout.json'}, {pdf_path} (4 A4 pages @ {DPI} dpi), {OUT_DIR / 'mat-preview.png'}")
    print(f"Rectangle {w:.0f} x {h:.0f} cm, markers {list(layout.marker_ids)} at {layout.marker_size_cm:.0f} cm")


if __name__ == "__main__":
    main()

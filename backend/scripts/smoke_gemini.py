"""Gemini smoke test: send a short video, get JSON back.

Run from the repo root:
    python backend/scripts/smoke_gemini.py                 # uses (or makes) samples/videos/smoke.mp4
    python backend/scripts/smoke_gemini.py path/to/clip.mp4 --fps 2

Needs GEMINI_API_KEY in .env (get one at https://aistudio.google.com/apikey).
If no video is given and samples/videos/smoke.mp4 is missing, a 9-second synthetic
clip is generated with OpenCV: a block slides left to right 3 times, so the right
answer is 3 cycles of about 3 s each.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402

DEFAULT_VIDEO = ROOT / "samples" / "videos" / "smoke.mp4"

SCHEMA = {
    "type": "object",
    "properties": {
        "cycle_count": {"type": "integer"},
        "cycles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "start_s": {"type": "number"},
                    "end_s": {"type": "number"},
                },
                "required": ["index", "start_s", "end_s"],
            },
        },
        "notes": {"type": "string"},
    },
    "required": ["cycle_count", "cycles"],
}

PROMPT = (
    "This video shows a repeated task. A cycle is one complete repeat of the motion. "
    "List every cycle with its start and end time in seconds from the start of the video. "
    "Reply only with JSON that matches the schema."
)


def make_synthetic_video(path: Path, cycles: int = 3, seconds_per_cycle: float = 3.0, fps: int = 10) -> None:
    import cv2
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 640, 360
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    frames_per_cycle = int(seconds_per_cycle * fps)
    for c in range(cycles):
        for f in range(frames_per_cycle):
            img = np.full((h, w, 3), 245, dtype=np.uint8)
            x = int(40 + (w - 160) * f / (frames_per_cycle - 1))
            cv2.rectangle(img, (x, 140), (x + 80, 220), (200, 80, 20), -1)
            cv2.putText(img, f"cycle {c + 1}", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (40, 40, 40), 2)
            writer.write(img)
    writer.release()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("video", nargs="?", type=Path, default=DEFAULT_VIDEO)
    parser.add_argument("--fps", type=float, default=2.0, help="frames per second Gemini samples (default 2)")
    parser.add_argument("--model", default=settings.gemini_model)
    args = parser.parse_args()

    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.", file=sys.stderr)
        return 2

    video: Path = args.video
    if not video.exists():
        if video != DEFAULT_VIDEO:
            print(f"Video not found: {video}", file=sys.stderr)
            return 2
        print(f"Making a synthetic test clip at {video.relative_to(ROOT)} ...")
        make_synthetic_video(video)

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)

    print(f"Uploading {video.name} ...")
    uploaded = client.files.upload(file=video)
    while uploaded.state and uploaded.state.name == "PROCESSING":
        time.sleep(2)
        uploaded = client.files.get(name=uploaded.name)
    if uploaded.state and uploaded.state.name == "FAILED":
        print("Gemini could not process the video.", file=sys.stderr)
        return 1

    print(f"Asking {args.model} (fps={args.fps}) ...")
    started = time.perf_counter()
    response = client.models.generate_content(
        model=args.model,
        contents=[
            types.Part(
                file_data=types.FileData(file_uri=uploaded.uri, mime_type=uploaded.mime_type),
                video_metadata=types.VideoMetadata(fps=args.fps),
            ),
            PROMPT,
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=SCHEMA,
            temperature=0,
        ),
    )
    elapsed = time.perf_counter() - started

    try:
        data = json.loads(response.text or "")
    except json.JSONDecodeError:
        print("Response was not valid JSON:\n" + (response.text or ""), file=sys.stderr)
        return 1

    print(json.dumps(data, indent=2))
    print(f"\nOK: valid JSON in {elapsed:.1f}s. Your API key works.")
    try:
        client.files.delete(name=uploaded.name)
    except Exception:  # cleanup is best effort
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

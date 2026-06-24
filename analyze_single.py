#!/usr/bin/env python3
"""Analyze a single video separately from the main batch.

Supports Instagram Reels, YouTube videos/Shorts, and Facebook Reels. Reuses
the tested stages in ``pipeline.py`` (download -> audio -> transcribe ->
screenshots -> metadata) but for ONE url, with a denser set of screenshots and
a separate output directory so it never mixes with the main ``output/`` batch
or its notes template.

Run:  python analyze_single.py [URL] [NUM_SCREENSHOTS]
Defaults: a sample YouTube Shorts URL, 11 screenshots (every 10%).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pipeline as P

# --- What to analyze, kept apart from the main batch ----------------------- #
DEFAULT_URL = "https://www.youtube.com/shorts/dQw4w9WgXcQ"
DEFAULT_NUM_SHOTS = 11  # "multiple" — every 10% of the clip
SEPARATE_OUTPUT = P.ROOT / "output_single"


def even_frame_positions(n: int) -> list[tuple[float, str]]:
    """n frames evenly spaced from 0% to 100%, with sortable 3-digit suffixes."""
    if n < 2:
        return [(0.0, "000")]
    positions = []
    for i in range(n):
        frac = i / (n - 1)
        pct = round(frac * 100)
        positions.append((frac, f"{pct:03d}"))
    return positions


def write_single_notes(video_id: str) -> Path:
    """A one-reel notes file inside the separate folder (not the batch template)."""
    meta_path = SEPARATE_OUTPUT / video_id / "metadata.json"
    metadata = {}
    if meta_path.exists():
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            metadata = {}
    body = (
        "# Video Analysis (single) — Notes\n\n"
        + P._video_section(1, video_id, metadata)
    )
    notes = SEPARATE_OUTPUT / video_id / "notes.md"
    notes.write_text(body, encoding="utf-8")
    return notes


def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    num_shots = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_NUM_SHOTS

    P.check_dependencies()

    # Point the reused pipeline functions at the separate folder + denser frames.
    P.OUTPUT_DIR = SEPARATE_OUTPUT
    P.ERROR_LOG = SEPARATE_OUTPUT / "errors.log"
    P.FRAME_POSITIONS = even_frame_positions(num_shots)
    SEPARATE_OUTPUT.mkdir(parents=True, exist_ok=True)

    video_id = P.extract_video_id(url)
    step = round(100 / (num_shots - 1)) if num_shots > 1 else 100
    P.log(f"Analyzing single video: {video_id}")
    P.log(f"Output: {SEPARATE_OUTPUT / video_id}")
    P.log(f"Screenshots: {num_shots} (every ~{step}%)")
    P.log(f"Whisper model: {P.WHISPER_MODEL}")
    P.load_whisper()

    ok = P.process_video(url, 1, 1)

    if ok:
        notes = write_single_notes(video_id)
        P.log(f"Notes saved to {notes}")
        P.log("Done.")
        return 0
    P.log(f"Failed. See {P.ERROR_LOG}")
    return 2


if __name__ == "__main__":
    sys.exit(main())

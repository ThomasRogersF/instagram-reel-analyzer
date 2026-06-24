#!/usr/bin/env python3
"""reel-analyzer pipeline.

Download a list of videos (Instagram Reels, YouTube videos/Shorts, Facebook Reels),
transcribe the audio with Whisper (locally), capture screenshots at key intervals,
and package everything into a structured output folder for later content analysis
with Claude.

Run:  python pipeline.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, parse_qs

# --------------------------------------------------------------------------- #
# Configuration  (all paths are relative to this file's directory)
# --------------------------------------------------------------------------- #

ROOT = Path(__file__).resolve().parent
INPUT_FILE = ROOT / "input" / "urls.txt"
OUTPUT_DIR = ROOT / "output"
ERROR_LOG = OUTPUT_DIR / "errors.log"

WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "base")
COOKIES_BROWSER = os.environ.get("COOKIES_BROWSER", "chrome")
# Optional Netscape-format cookies file. If COOKIES_FILE is unset, a cookies.txt
# in the project root is used automatically when present. This is the most
# reliable Instagram auth (Chrome 127+ browser cookies fail — app-bound encryption).
COOKIES_FILE = os.environ.get("COOKIES_FILE", "")
# cookies.txt is the most reliable auth for Instagram and Facebook (Chrome 127+
# browser cookies fail due to app-bound encryption; Firefox still works).

# Fractional positions for screenshots and their filename suffixes.
FRAME_POSITIONS = [
    (i / 20, f"{i * 5:03d}")
    for i in range(21)
]

MIN_DURATION_FOR_SCREENSHOTS = 3.0  # seconds
TRANSCRIPT_PREVIEW_CHARS = 300

NOTES_TEMPLATE_FILE = OUTPUT_DIR / "notes_template.md"
NOTES_PLACEHOLDER = (
    "[DESCRIBE THE VIDEO HERE — format, hook type, visual style, energy, "
    "what makes it work, anything notable]"
)

# Whisper model is loaded once and reused for every video.
_WHISPER = None


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run a subprocess command, capturing output.

    Never raises on non-zero exit; callers inspect returncode / stderr.
    """
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def format_timestamp(seconds: float) -> str:
    """Format seconds as M:SS (or H:MM:SS for clips over an hour)."""
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def safe_id(raw: str) -> str:
    """Make a string filesystem-safe (slashes/spaces/specials -> underscore)."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw.strip())
    cleaned = cleaned.strip("._")
    return cleaned or "video"


def extract_video_id(url: str) -> str:
    """Pull a clean, filesystem-safe id from a video URL.

    Returns a prefixed id for YouTube (yt_…) and Facebook (fb_…) so that
    output folders are clearly labelled by platform. Instagram ids are left
    without a prefix for backwards compatibility with existing output folders.
    """
    parsed = urlparse(url)
    host = parsed.netloc.lower().removeprefix("www.")
    path = parsed.path.rstrip("/")

    # YouTube: youtube.com/watch?v=ID, youtube.com/shorts/ID, youtu.be/ID
    if "youtube.com" in host or host == "youtu.be":
        if host == "youtu.be":
            slug = path.rsplit("/", 1)[-1]
        else:
            m = re.search(r"/shorts/([^/?#]+)", path, re.IGNORECASE)
            if m:
                slug = m.group(1)
            else:
                slug = (parse_qs(parsed.query).get("v") or [""])[0]
        if slug:
            return "yt_" + safe_id(slug)

    # Facebook CDN direct links: video-*.xx.fbcdn.net
    if "fbcdn.net" in host:
        efg = (parse_qs(parsed.query).get("efg") or [""])[0]
        if efg:
            try:
                import base64 as _b64
                import json as _json
                data = _json.loads(_b64.b64decode(efg + "==").decode("utf-8", errors="replace"))
                asset_id = data.get("xpv_asset_id")
                if asset_id:
                    return "fb_" + str(asset_id)
            except Exception:
                pass
        slug = path.rsplit("/", 1)[-1]
        slug = slug.rsplit(".", 1)[0] if "." in slug else slug
        return "fb_" + safe_id(slug)[:40]

    # Facebook: facebook.com/reel/ID, facebook.com/watch?v=ID,
    #           facebook.com/share/r/ID, fb.watch/ID
    if "facebook.com" in host or host == "fb.watch":
        if host == "fb.watch":
            slug = path.rsplit("/", 1)[-1]
        else:
            m = re.search(r"/(?:reel|reels|share/r(?:eel)?)/([^/?#]+)", path, re.IGNORECASE)
            if m:
                slug = m.group(1)
            else:
                slug = (parse_qs(parsed.query).get("v") or [""])[0]
        if slug:
            return "fb_" + safe_id(slug)

    # Instagram: /reel/ID, /reels/ID, /p/ID, /tv/ID
    m = re.search(r"instagram\.com/(?:reel|reels|p|tv)/([^/?#]+)", url, re.IGNORECASE)
    if m:
        return safe_id(m.group(1))

    # Fallback: last non-empty path segment.
    slug = path.rsplit("/", 1)[-1] if "/" in path else path
    return safe_id(slug) if slug else "video"


def read_urls(path: Path) -> list[str]:
    """Read URLs, skipping blank lines and lines starting with '#'."""
    if not path.exists():
        log(f"[ERROR] Input file not found: {path}")
        return []
    urls = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        urls.append(line)
    return urls


# --------------------------------------------------------------------------- #
# Dependency checks
# --------------------------------------------------------------------------- #

def check_dependencies() -> None:
    missing = [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]
    if missing:
        log(f"[ERROR] Required tool(s) not found on PATH: {', '.join(missing)}")
        log("        Install ffmpeg (it includes ffprobe) and re-run. See README.md.")
        sys.exit(1)
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        log("[ERROR] yt-dlp is not installed. Run: pip install -r requirements.txt")
        sys.exit(1)
    try:
        import whisper  # noqa: F401
    except ImportError:
        log("[ERROR] openai-whisper is not installed. Run: pip install -r requirements.txt")
        sys.exit(1)


def load_whisper():
    global _WHISPER
    if _WHISPER is None:
        import whisper
        log(f"Loading Whisper model '{WHISPER_MODEL}' (first run may download it)...")
        _WHISPER = whisper.load_model(WHISPER_MODEL)
    return _WHISPER


# --------------------------------------------------------------------------- #
# Stage 1 — download (yt-dlp, with cookie fallback)
# --------------------------------------------------------------------------- #

def _ytdlp_cmd(url: str, out_dir: Path, extra_args: list[str] | None = None) -> list[str]:
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--no-playlist",
        "--no-progress",
        "-f", "bv*+ba/b",
        "--merge-output-format", "mp4",
        "--write-info-json",
        "-o", str(out_dir / "video.%(ext)s"),
    ]
    if extra_args:
        cmd += extra_args
    cmd.append(url)
    return cmd


def _cookies_file_path() -> Path | None:
    """Netscape-format cookies file to use, if configured or present."""
    if COOKIES_FILE:
        p = Path(COOKIES_FILE)
        if not p.is_absolute():
            p = ROOT / p
        return p if p.exists() else None
    default = ROOT / "cookies.txt"
    return default if default.exists() else None


def _auth_attempts() -> list[tuple[str, list[str]]]:
    """Ordered fallback auth methods to try after a plain (no-auth) attempt."""
    attempts: list[tuple[str, list[str]]] = []
    cookies_file = _cookies_file_path()
    if cookies_file is not None:
        attempts.append(
            (f"cookies file '{cookies_file.name}'", ["--cookies", str(cookies_file)])
        )
    attempts.append(
        (f"--cookies-from-browser {COOKIES_BROWSER}",
         ["--cookies-from-browser", COOKIES_BROWSER])
    )
    return attempts


def find_downloaded_video(out_dir: Path) -> Path | None:
    """Locate the produced video file (ignoring metadata / temp files)."""
    candidates = [
        p for p in out_dir.glob("video.*")
        if p.suffix.lower() not in {".json", ".part", ".ytdl", ".temp"}
        and not p.name.endswith(".info.json")
    ]
    candidates.sort()
    for p in candidates:  # prefer an actual mp4
        if p.suffix.lower() == ".mp4":
            return p
    return candidates[0] if candidates else None


def ensure_mp4(video_path: Path) -> Path:
    """Guarantee the video lives at video.mp4 (remux if needed)."""
    if video_path.suffix.lower() == ".mp4":
        return video_path
    target = video_path.with_name("video.mp4")
    proc = run(["ffmpeg", "-y", "-i", str(video_path), "-c", "copy", str(target)])
    if proc.returncode != 0 or not target.exists():
        proc = run(["ffmpeg", "-y", "-i", str(video_path), str(target)])  # re-encode
    if target.exists():
        try:
            video_path.unlink()
        except OSError:
            pass
        return target
    return video_path


def download_video(url: str, out_dir: Path) -> Path:
    # Try without auth first, then each fallback (cookies file, then browser
    # cookies) in order until one succeeds.
    attempts = [("no cookies", None)] + _auth_attempts()
    last_err = ""
    for i, (label, extra) in enumerate(attempts):
        if i > 0:
            log(f"    Retrying with {label} ...")
        proc = run(_ytdlp_cmd(url, out_dir, extra))
        if proc.returncode == 0:
            video = find_downloaded_video(out_dir)
            if video is not None:
                return ensure_mp4(video)
            last_err = "yt-dlp reported success but no video file was found."
        else:
            last_err = (proc.stderr or "").strip()
    log(f"[FAILED] {url} — try adding cookies manually")
    raise RuntimeError(last_err or "yt-dlp failed.")


def read_info_json(out_dir: Path) -> dict:
    info_path = out_dir / "video.info.json"
    if info_path.exists():
        try:
            return json.loads(info_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


# --------------------------------------------------------------------------- #
# Stage 2 — audio extraction (ffmpeg)
# --------------------------------------------------------------------------- #

def extract_audio(video_path: Path, audio_path: Path) -> None:
    proc = run([
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le",
        str(audio_path),
    ])
    if proc.returncode != 0 or not audio_path.exists():
        raise RuntimeError(
            "ffmpeg audio extraction failed.\n" + (proc.stderr or "").strip()
        )


# --------------------------------------------------------------------------- #
# Stage 3 — transcription (Whisper, local)
# --------------------------------------------------------------------------- #

def transcribe(audio_path: Path) -> dict:
    model = load_whisper()
    import torch
    fp16 = bool(torch.cuda.is_available())
    return model.transcribe(str(audio_path), fp16=fp16, verbose=False)


def write_transcripts(result: dict, txt_path: Path, json_path: Path) -> None:
    segments = result.get("segments") or []
    lines = []
    for seg in segments:
        ts = format_timestamp(seg.get("start", 0.0) or 0.0)
        text = (seg.get("text") or "").strip()
        if text:
            lines.append(f"[{ts}] {text}")
    if not lines:
        whole = (result.get("text") or "").strip()
        if whole:
            lines.append(f"[0:00] {whole}")
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# --------------------------------------------------------------------------- #
# Stage 4 — screenshots (ffmpeg / ffprobe)
# --------------------------------------------------------------------------- #

def get_duration(video_path: Path, info: dict) -> float:
    proc = run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ])
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            return float(proc.stdout.strip())
        except ValueError:
            pass
    dur = info.get("duration")
    if isinstance(dur, (int, float)):
        return float(dur)
    return 0.0


def _ffmpeg_grab(video_path: Path, out: Path, *, ss: float | None = None,
                 sseof: float | None = None) -> bool:
    cmd = ["ffmpeg", "-y"]
    if sseof is not None:           # seek relative to end-of-file (negative)
        cmd += ["-sseof", f"{sseof:.3f}"]
    if ss is not None:              # absolute seek
        cmd += ["-ss", f"{ss:.3f}"]
    cmd += ["-i", str(video_path), "-frames:v", "1", "-q:v", "2", "-update", "1", str(out)]
    proc = run(cmd)
    return proc.returncode == 0 and out.exists()


def extract_screenshots(video_path: Path, duration: float, shots_dir: Path) -> list[float]:
    shots_dir.mkdir(parents=True, exist_ok=True)
    timestamps = []
    for frac, suffix in FRAME_POSITIONS:
        out = shots_dir / f"frame_{suffix}.jpg"
        if frac >= 1.0:
            # Last frame: fast-seeking to an absolute near-end timestamp can
            # overshoot EOF and yield nothing, so seek relative to the end,
            # backing off until a real frame is decoded.
            ts = max(0.0, duration - 0.1)
            ok = False
            for back in (0.1, 0.3, 0.6, 1.0):
                if back > duration:
                    continue
                if _ffmpeg_grab(video_path, out, sseof=-back):
                    ts = max(0.0, duration - back)
                    ok = True
                    break
            if not ok:  # final fallback: accurate absolute seek
                ts = max(0.0, duration - 0.1)
                ok = _ffmpeg_grab(video_path, out, ss=ts)
        else:
            ts = max(0.0, min(frac * duration, duration))
            ok = _ffmpeg_grab(video_path, out, ss=ts)
        if not ok:
            log(f"    [WARN] Failed to extract frame {out.name} (~{ts:.2f}s)")
        timestamps.append(round(ts, 3))
    return timestamps


# --------------------------------------------------------------------------- #
# Stage 5 — metadata
# --------------------------------------------------------------------------- #

def write_metadata(meta_path: Path, *, url: str, video_id: str, info: dict,
                   duration: float, language: str, frame_timestamps: list[float],
                   transcript_text: str) -> None:
    metadata = {
        "url": url,
        "video_id": video_id,
        "title": info.get("title") or info.get("fulltitle") or video_id,
        "duration_seconds": round(duration, 2),
        "language": language,
        "frame_timestamps": frame_timestamps,
        "transcript_preview": (transcript_text or "").strip()[:TRANSCRIPT_PREVIEW_CHARS],
    }
    meta_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# --------------------------------------------------------------------------- #
# Error logging
# --------------------------------------------------------------------------- #

def log_error(url: str, exc: Exception) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with ERROR_LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"\n===== {datetime.now().isoformat(timespec='seconds')} =====\n")
        fh.write(f"URL: {url}\n")
        fh.write(f"Error: {exc}\n")
        fh.write(traceback.format_exc())
        fh.write("\n")


# --------------------------------------------------------------------------- #
# Notes template (human-fills-in observations later)
# --------------------------------------------------------------------------- #

def _format_duration(value) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return "unknown"
    return str(int(f)) if f == int(f) else f"{f:.2f}"


def _quote_preview(preview: str) -> str:
    preview = (preview or "").strip()
    if not preview:
        return "> _(no transcript available)_"
    return "\n".join("> " + line for line in preview.splitlines())


def _video_section(n: int, video_id: str, metadata: dict) -> str:
    title = metadata.get("title") or "untitled"
    return (
        "---\n\n"
        f"## Video {n} — {video_id}\n"
        f"**URL:** {metadata.get('url', '')}\n"
        f"**Duration:** {_format_duration(metadata.get('duration_seconds'))} seconds\n"
        f"**Language detected:** {metadata.get('language', 'unknown')}\n"
        f"**Title:** {title}\n\n"
        "**Transcript preview:**\n"
        f"{_quote_preview(metadata.get('transcript_preview'))}\n\n"
        f"**Screenshots:** output/{video_id}/screenshots/\n\n"
        "**Your notes:**\n"
        f"{NOTES_PLACEHOLDER}\n"
    )


def _failed_section(n: int, video_id: str, url: str) -> str:
    return (
        "---\n\n"
        f"## Video {n} — {video_id} ⚠️ FAILED — see errors.log\n"
        f"**URL:** {url}\n"
    )


def generate_notes_template() -> Path:
    """Build output/notes_template.md from the URLs and their metadata.json files.

    Videos are numbered in input order. Those with a metadata.json are pre-filled;
    any without one are marked as failed. Shared by pipeline.py and
    regenerate_notes.py so both produce an identical template.
    """
    urls = read_urls(INPUT_FILE)
    header = (
        "# Video Analysis — Notes Template\n\n"
        "One section per video. Successful videos are pre-filled; add your own "
        "observations under **Your notes** (voice-to-text works well here).\n"
    )
    blocks = [header]
    for n, url in enumerate(urls, start=1):
        video_id = extract_video_id(url)
        meta_path = OUTPUT_DIR / video_id / "metadata.json"
        metadata = None
        if meta_path.exists():
            try:
                metadata = json.loads(meta_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                metadata = None
        if metadata is not None:
            metadata.setdefault("url", url)
            blocks.append(_video_section(n, video_id, metadata))
        else:
            blocks.append(_failed_section(n, video_id, url))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    NOTES_TEMPLATE_FILE.write_text("\n".join(blocks), encoding="utf-8")
    return NOTES_TEMPLATE_FILE


# --------------------------------------------------------------------------- #
# Per-video orchestration
# --------------------------------------------------------------------------- #

def process_video(url: str, idx: int, total: int) -> bool:
    tag = f"[{idx}/{total}]"
    video_id = extract_video_id(url)
    out_dir = OUTPUT_DIR / video_id
    meta_path = out_dir / "metadata.json"

    if meta_path.exists():
        log(f"{tag} Skipping {video_id} (already processed)")
        return True

    out_dir.mkdir(parents=True, exist_ok=True)
    audio_path = out_dir / "audio.wav"

    try:
        log(f"{tag} Downloading {video_id} ...")
        video_path = download_video(url, out_dir)
        info = read_info_json(out_dir)

        log(f"{tag} Extracting audio ...")
        extract_audio(video_path, audio_path)

        log(f"{tag} Transcribing ({WHISPER_MODEL}) ...")
        result = transcribe(audio_path)
        language = result.get("language") or "unknown"
        write_transcripts(result, out_dir / "transcript.txt", out_dir / "transcript.json")

        duration = get_duration(video_path, info)

        log(f"{tag} Extracting screenshots ...")
        if duration < MIN_DURATION_FOR_SCREENSHOTS:
            log(f"{tag} [WARN] Video is only {duration:.2f}s "
                f"(< {MIN_DURATION_FOR_SCREENSHOTS:.0f}s) — skipping screenshots")
            frame_timestamps: list[float] = []
        else:
            frame_timestamps = extract_screenshots(
                video_path, duration, out_dir / "screenshots"
            )

        log(f"{tag} Writing metadata ...")
        write_metadata(
            meta_path,
            url=url, video_id=video_id, info=info, duration=duration,
            language=language, frame_timestamps=frame_timestamps,
            transcript_text=result.get("text", ""),
        )

        log(f"{tag} Done: {video_id}")
        return True
    except Exception as exc:  # noqa: BLE001 — isolate failures per video
        log(f"{tag} [ERROR] {video_id}: {exc}")
        log_error(url, exc)
        return False
    finally:
        if audio_path.exists():
            try:
                audio_path.unlink()
            except OSError:
                pass


def main() -> int:
    check_dependencies()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    urls = read_urls(INPUT_FILE)
    if not urls:
        log(f"No URLs to process. Add video URLs to {INPUT_FILE}")
        return 1

    total = len(urls)
    log(f"Found {total} URL(s). Whisper model: {WHISPER_MODEL}")

    # Load the model once up front so a bad model name fails fast.
    load_whisper()

    succeeded = 0
    for idx, url in enumerate(urls, start=1):
        if process_video(url, idx, total):
            succeeded += 1

    log("")
    log(f"Finished: {succeeded}/{total} succeeded, {total - succeeded} failed.")
    if succeeded != total:
        log(f"See {ERROR_LOG} for details on failures.")

    generate_notes_template()
    log("Notes template saved to output/notes_template.md")

    return 0 if succeeded == total else 2


if __name__ == "__main__":
    sys.exit(main())

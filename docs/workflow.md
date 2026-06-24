# reel-analyzer — Pipeline Workflow

This document explains what `pipeline.py` does, step by step, and how its output
is meant to be used.

## Overview

`reel-analyzer` turns a flat list of Instagram Reel URLs into structured,
analysis-ready packages. For each URL it runs five stages —
**download → extract audio → transcribe → screenshot → summarize.** Each video is
independent: a failure on one is logged and the pipeline moves on to the next.

## Inputs

- `input/urls.txt` — one Reel URL per line. Blank lines and lines beginning with
  `#` are ignored.
- Environment variables:
  - `WHISPER_MODEL` (default `base`)
  - `COOKIES_BROWSER` (default `chrome`)

## Stages (per video)

### 0. Resolve a video id and skip-check
A filesystem-safe `video_id` is extracted from the URL slug
(`.../reel/DItetY9yivS/` → `DItetY9yivS`; any unsafe characters become
underscores). If `output/<video_id>/metadata.json` already exists, the video is
skipped — the pipeline is **resumable**.

### 1. Download (yt-dlp)
The reel is downloaded to `output/<video_id>/video.mp4`.
- **First attempt: no cookies.**
- On failure (e.g. HTTP 401/403 / login required), retry with each available
  fallback in order: a **`cookies.txt`** file (if present in the project root or
  pointed to by `COOKIES_FILE`), then **`--cookies-from-browser <browser>`**.
- If all attempts fail: print `[FAILED] <url> — try adding cookies manually` and
  record the error in `output/errors.log`.

> Note: on Chrome 127+ (Windows), `--cookies-from-browser` cannot decrypt cookies
> (app-bound encryption), so a `cookies.txt` file is the reliable method.

yt-dlp's metadata is saved alongside as `video.info.json` (used for the title).

### 2. Extract audio (ffmpeg)
Audio is extracted to a temporary `audio.wav` — 16 kHz, mono, 16-bit PCM, which is
the ideal input for Whisper. The temp file is deleted once transcription finishes.

### 3. Transcribe (Whisper, local)
The Whisper model (default `base`) transcribes the audio. Two files are written:
- `transcript.txt` — human-readable, timestamped lines:
  `[0:03] hola, bienvenidos...`
- `transcript.json` — the full Whisper result (segments with start/end times,
  the detected language, token data, etc.)

The model is loaded **once** and reused across all videos for speed.

### 4. Screenshots (ffmpeg)
The video duration is read with `ffprobe`, then five frames are captured at
**0%, 25%, 50%, 75%, and 100%** of the duration:
`screenshots/frame_00.jpg … frame_100.jpg`.
- The 100% frame is taken just before the very end so a real frame is captured.
- **Clips under 3 seconds skip screenshots** (logged as a warning); the rest of
  the package is still produced.

### 5. Metadata summary
`metadata.json` is written with:
- `url`, `video_id`, `title` (from yt-dlp), `duration_seconds`, `language`
  (detected by Whisper)
- `frame_timestamps` — the exact second each screenshot was taken at
- `transcript_preview` — the first 300 characters of the transcript

## Outputs

```
output/
├── errors.log                 # appended per failure; the pipeline never stops on one error
└── <video_id>/
    ├── video.mp4
    ├── video.info.json        # raw yt-dlp metadata
    ├── transcript.txt
    ├── transcript.json
    ├── screenshots/frame_00..100.jpg
    └── metadata.json
```

## Designed for Claude content analysis

The output is intentionally structured so each video folder can be fed directly
to Claude. With the transcript (what is said, and when), the key-moment
screenshots (what is shown), and the metadata (length, language, title), Claude
can analyze:

- **Hook structure** — how the first 1–3 seconds grab attention
- **Pacing** — segment lengths, information density, cut rhythm
- **Format** — talking head, B-roll, text-on-screen, tutorial, story, etc.
- **Visual style** — framing, on-screen text, transitions

Those insights then inform how SpanishVIP adapts the winning formats for its own
nurturing content.

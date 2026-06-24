# reel-analyzer

Downloads, transcribes, and screenshots videos (Instagram Reels, YouTube
videos/Shorts, Facebook Reels), then packages each one into a structured folder
for later content analysis with Claude.

## Run
```
python pipeline.py
```
- `python regenerate_notes.py` — rebuild notes template from existing output

## Configuration
- `WHISPER_MODEL` (env) — Whisper model. Default `base`. Options: `tiny`, `base`,
  `small`, `medium`, `large`.
- `COOKIES_BROWSER` (env) — browser for the cookie fallback. Default `chrome`.
- `cookies.txt` in project root (or `COOKIES_FILE` env) — auth for Instagram and
  Facebook. Most reliable; Chrome 127+ browser cookies fail (app-bound encryption).
  Firefox works. YouTube typically doesn't need cookies.
- Input URLs: `input/urls.txt` — one URL per line (Instagram, YouTube, or Facebook);
  blank lines and `#` comments are ignored.
  - YouTube output folders are prefixed `yt_`, Facebook folders `fb_`, Instagram
    folders have no prefix (backwards-compatible).

## Output (per video, under `output/<video_id>/`)
- `video.mp4` — downloaded reel
- `transcript.txt` — timestamped plain text (`[0:03] hola...`)
- `transcript.json` — full Whisper segments
- `screenshots/frame_00..100.jpg` — frames at 0 / 25 / 50 / 75 / 100%
- `metadata.json` — url, title, duration, language, frame timestamps, transcript preview
- `output/errors.log` — per-video failures (the pipeline continues on error)
- `output/notes_template.md` — one section per video for human observations (auto-generated)

## Notes
- **ffmpeg + ffprobe must be installed separately** (not via pip) and on PATH.
- Whisper runs locally — no API calls.
- Already-processed videos (those with a `metadata.json`) are skipped.
- Download tries: no cookies → `cookies.txt` (if present) → `--cookies-from-browser`.
- Clips under 3 seconds skip screenshots (logged as a warning).

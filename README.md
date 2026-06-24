# reel-analyzer

A small Python pipeline that takes a list of Instagram Reel URLs and, for each one,
**downloads the video, transcribes the audio locally with Whisper, captures
screenshots at key intervals, and writes a metadata summary.** Each per-video
folder is designed to be handed to Claude for content analysis — hook structure,
pacing, format, and visual style — so the formats can be adapted for SpanishVIP
nurturing content.

## What you get per video

```
output/<video_id>/
├── video.mp4
├── transcript.txt        # [0:03] timestamped, human-readable
├── transcript.json       # full Whisper segments
├── screenshots/
│   ├── frame_00.jpg       # first frame (~0%)
│   ├── frame_25.jpg       # ~25%
│   ├── frame_50.jpg       # ~50%
│   ├── frame_75.jpg       # ~75%
│   └── frame_100.jpg      # last frame (~100%)
└── metadata.json         # url, title, duration, language, frame timestamps, transcript preview
```

## Setup

### 1. Install ffmpeg (required — not a pip package)

ffmpeg ships both `ffmpeg` and `ffprobe`, both of which this pipeline uses.

- **Windows:** `winget install Gyan.FFmpeg` (or download from <https://ffmpeg.org>
  and add the `bin` folder to your PATH)
- **macOS:** `brew install ffmpeg`
- **Linux:** `sudo apt install ffmpeg`

Verify with `ffmpeg -version` and `ffprobe -version`.

### 2. Install Python dependencies

```
pip install -r requirements.txt
```

For a smaller **CPU-only** PyTorch install:

```
pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
pip install yt-dlp==2024.12.13 openai-whisper==20240930
```

### 3. Add your URLs

Edit `input/urls.txt` — one Reel URL per line. Blank lines and lines starting
with `#` are ignored. (16 example URLs come pre-populated.)

## Run

```
python pipeline.py
```

You'll see per-video progress:

```
[1/16] Downloading DItetY9yivS ...
[1/16] Extracting audio ...
[1/16] Transcribing (base) ...
[1/16] Extracting screenshots ...
[1/16] Writing metadata ...
[1/16] Done: DItetY9yivS
```

### Choosing a Whisper model

`base` is the default (good speed/quality balance on CPU). Override via env var:

```powershell
# Windows PowerShell
$env:WHISPER_MODEL = "small"; python pipeline.py
```

```bash
# macOS / Linux
WHISPER_MODEL=small python pipeline.py
```

Models, smallest → largest: `tiny`, `base`, `small`, `medium`, `large`. Larger is
more accurate but slower and uses more memory.

## Instagram authentication (cookies)

Most Reels now require a logged-in session. For each download the pipeline tries,
in order: **(1)** no cookies, **(2)** a `cookies.txt` file if present, **(3)** your
browser's cookies (`--cookies-from-browser chrome` by default).

### Recommended: a `cookies.txt` file (most reliable)

On **Chrome 127+ for Windows, `--cookies-from-browser` no longer works** — cookies
are protected by app-bound encryption and yt-dlp cannot decrypt them
([yt-dlp #10927](https://github.com/yt-dlp/yt-dlp/issues/10927)). Use a cookies
file instead:

1. Log into Instagram in your browser.
2. Install a cookie-export extension such as **"Get cookies.txt LOCALLY"**.
3. While on instagram.com, export cookies in **Netscape** format.
4. Save the file as `cookies.txt` in the project root (next to `pipeline.py`), or
   set `COOKIES_FILE` to its path.
5. Run `python pipeline.py` — the cookie file is used automatically.

> ⚠️ Keep `cookies.txt` private — it grants access to your Instagram session.
> Don't commit it to version control.

### Alternative: browser cookies

`--cookies-from-browser` still works with **Firefox** (no app-bound encryption):

```powershell
$env:COOKIES_BROWSER = "firefox"; python pipeline.py
```

If every method fails you'll see `[FAILED] <url> — try adding cookies manually`.

## Behavior notes

- **Resumable:** videos that already have a `metadata.json` are skipped.
- **Fault tolerant:** an error on one video is logged to `output/errors.log` and
  the pipeline continues with the next.
- **Short clips:** videos under 3 seconds skip screenshots (logged as a warning).
- Whisper runs **entirely locally** — no audio leaves your machine.

## Feeding output to Claude

Each `output/<video_id>/` folder is a self-contained analysis package: the
transcript (text + timestamps), the key-moment screenshots, and the metadata.
Hand one or more folders to Claude and ask it to analyze hook structure, pacing,
format, and visual style. See [`docs/workflow.md`](docs/workflow.md) for details.

## Troubleshooting

- **`ffmpeg not found`** — ffmpeg/ffprobe aren't on your PATH. See step 1.
- **All downloads fail** — your pinned `yt-dlp` may be out of date for Instagram;
  run `pip install -U yt-dlp`.
- **Cookie errors** — make sure you're logged into Instagram in the chosen browser
  and that the browser is closed.
- **Slow transcription** — use a smaller model (`WHISPER_MODEL=tiny`) or install a
  CUDA build of PyTorch if you have a GPU.

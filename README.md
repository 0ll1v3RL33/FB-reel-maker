# Reels Maker — 9:16 Facebook Reels template

One fixed 1080×1920 black template:

| Part | Position |
|---|---|
| Brand logo (locked PNG) | centred at **y = 260** |
| 16:9 video, never cropped | **1080×608** at **y = 656** (ends at 1264) |
| Title (bold, ALL CAPS, emoji) | starts at **y = 1280**, kept above **y = 1520** |

## Setup (one time)

1. Install **Python 3** from python.org (on Windows, tick **"Add python.exe to PATH"**).
2. Install **FFmpeg**:
   - Windows: open Command Prompt and run `winget install Gyan.FFmpeg`, then close and reopen it
   - macOS: `brew install ffmpeg`
3. Unzip this folder anywhere.

## Run

- **Windows:** double-click `Start Reels Maker (Windows).bat`
- **macOS/Linux:** `./start_mac_linux.sh`

The first run installs Flask, yt-dlp and Pillow into a local `.venv` folder. Your browser then opens **http://127.0.0.1:5000**.

## How to use

1. **Logo:** click *Replace / resize logo*, upload your PNG, set its height, then click *Save & lock*. It is kept in `data/logo.png` and used on every reel.
2. **Load video:** paste a YouTube link and click *Load*, or drop a local video file.
3. **Trim:** type the start and end times (`01:15` → `01:58`), or play the video and press **I** / **O** to set the start and end at the playhead. The preview loops the clip.
   - Space = play/pause; ← → = step one frame; Shift + ← → = jump 5 s
4. **Title:** type your hook. Choose a font (Anton, Impact or Montserrat ExtraBold/Black) and set the size. *Auto-shrink* keeps the title above the Facebook caption area.
5. **Export:** click *Export MP4*. The file is saved in the `exports/` folder and is also offered as a download.

## How the export works

The browser draws the logo and title into a transparent 1080×1920 PNG, so emoji keep their full colour. FFmpeg then:
scales the clip to fit 1080×608 (letterboxed if it isn't 16:9) → pads it onto the black 1080×1920 canvas at y = 656 → lays the PNG on top → encodes H.264 + AAC with `+faststart`.
The clip keeps its original frame rate. The preview shows exactly what gets rendered (the guide lines are not exported).

## Troubleshooting

- **"Sign in to confirm you're not a bot"** or another YouTube error: the start script updates yt-dlp each time, which usually fixes it. If not, start the app with your browser's cookies:
  Windows: `set YTDLP_COOKIES_BROWSER=chrome` then `.venv\Scripts\python app.py` (mac: `YTDLP_COOKIES_BROWSER=chrome .venv/bin/python app.py`)
- **Quality/size:** change `"crf"` in `data/config.json` (18 = higher quality and larger file, 23 = smaller file).
- **Port in use:** set `PORT=5050` before running.

## Phone version (docs folder)

The `docs` folder is a phone-only copy of the editor that runs entirely in Chrome on Android. It needs no Python or computer, and you install it from Chrome like an app.

- **Video:** choose one saved on your phone. YouTube links don't work in the phone version.
- **Export:** the clip plays through once while it records, so a 40-second clip takes about 40 seconds. Keep the app open and the screen on.
- **Output:** MP4 (H.264 + AAC) at 1080×1920. Tap **Save to phone** (goes to Downloads) or **Share** to send it straight to Facebook.
- **Saved on the phone:** your logo, font settings and last title.

To host it free, put the repository on GitHub and turn on **Settings → Pages → Deploy from a branch → main → /docs**. The repository must be **Public**.

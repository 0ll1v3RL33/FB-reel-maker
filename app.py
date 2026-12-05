"""
Reels Maker - 9:16 Facebook Reels creator
Layout (1080x1920, black): logo centred at y=260 | 16:9 video 1080x608 at y=656 | title from y=1280 (safe limit y=1520)

Run:  python app.py   then open http://127.0.0.1:5000
Needs: Python 3.9+, FFmpeg on PATH, pip install -r requirements.txt
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser

from flask import Flask, jsonify, request, send_file, send_from_directory, abort

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
SOURCES = os.path.join(DATA, "sources")      # downloaded / uploaded source videos
EXPORTS = os.path.join(BASE, "exports")      # finished reels
LOGO_PATH = os.path.join(DATA, "logo.png")
CONFIG_PATH = os.path.join(DATA, "config.json")
for d in (DATA, SOURCES, EXPORTS):
    os.makedirs(d, exist_ok=True)

# ---- fixed template geometry (pixels on the 1080x1920 canvas) ----
CANVAS_W, CANVAS_H = 1080, 1920
VIDEO_W, VIDEO_H, VIDEO_Y = 1080, 608, 656     # 656..1264, centred in the frame
TITLE_Y, SAFE_Y = 1280, 1520
LOGO_CY = 260

DEFAULT_CONFIG = {
    "logo_height": 300,      # px on the 1080x1920 canvas
    "font": "Anton",
    "font_size": 72,
    "line_height": 1.12,
    "auto_fit": True,
    "crf": 20,
}

app = Flask(__name__, static_folder=os.path.join(BASE, "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024 * 1024  # 4 GB uploads

JOBS = {}
JOBS_LOCK = threading.Lock()


# ---------------------------------------------------------------- helpers
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def new_job(kind):
    jid = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[jid] = {"id": jid, "kind": kind, "status": "running", "progress": 0.0,
                     "message": "Starting…", "result": None, "error": None}
    return jid


def update_job(jid, **kw):
    with JOBS_LOCK:
        if jid in JOBS:
            JOBS[jid].update(kw)


def ffmpeg_bin():
    return shutil.which("ffmpeg")


def probe(path):
    """Return duration (s), width, height of a video using ffprobe."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height:format=duration",
             "-of", "json", path],
            capture_output=True, text=True, timeout=60).stdout
        j = json.loads(out)
        s = (j.get("streams") or [{}])[0]
        return {"duration": float(j.get("format", {}).get("duration", 0) or 0),
                "width": s.get("width"), "height": s.get("height")}
    except Exception:
        return {}


def has_audio(path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return True
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a",
                          "-show_entries", "stream=index", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout
    return bool(out.strip())


def safe_name(text, fallback="reel"):
    text = re.sub(r"[^\w\s-]", "", text or "", flags=re.UNICODE)
    text = re.sub(r"\s+", "_", text.strip())[:60].strip("_")
    return text or fallback


def source_path(source_id):
    if not re.fullmatch(r"[\w-]+", source_id or ""):
        return None
    for name in os.listdir(SOURCES):
        if os.path.splitext(name)[0] == source_id:
            return os.path.join(SOURCES, name)
    return None


# ---------------------------------------------------------------- pages
@app.route("/")
def index():
    return send_from_directory(os.path.join(BASE, "static"), "index.html")


@app.route("/api/status")
def status():
    try:
        import yt_dlp  # noqa: F401
        ytdlp = True
    except Exception:
        ytdlp = bool(shutil.which("yt-dlp"))
    return jsonify({"ffmpeg": bool(ffmpeg_bin()), "ytdlp": ytdlp,
                    "has_logo": os.path.exists(LOGO_PATH), "config": load_config(),
                    "layout": {"canvas": [CANVAS_W, CANVAS_H], "video": [VIDEO_W, VIDEO_H, VIDEO_Y],
                               "title_y": TITLE_Y, "safe_y": SAFE_Y, "logo_cy": LOGO_CY}})


@app.route("/api/config", methods=["POST"])
def set_config():
    cfg = load_config()
    body = request.get_json(force=True) or {}
    for k in DEFAULT_CONFIG:
        if k in body:
            cfg[k] = body[k]
    save_config(cfg)
    return jsonify(cfg)


# ---------------------------------------------------------------- logo
@app.route("/api/logo", methods=["GET"])
def get_logo():
    if not os.path.exists(LOGO_PATH):
        abort(404)
    return send_file(LOGO_PATH, mimetype="image/png", max_age=0)


@app.route("/api/logo", methods=["POST"])
def upload_logo():
    f = request.files.get("logo")
    if not f:
        return jsonify({"error": "No file"}), 400
    tmp = LOGO_PATH + ".tmp"
    f.save(tmp)
    # normalise to PNG (keeps transparency) if Pillow is available
    try:
        from PIL import Image
        with Image.open(tmp) as im:
            im.convert("RGBA").save(LOGO_PATH, "PNG")
        os.remove(tmp)
    except Exception:
        os.replace(tmp, LOGO_PATH)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- sources
def _ytdlp_worker(jid, url):
    try:
        try:
            import yt_dlp
        except ImportError:
            yt_dlp = None

        vid = "yt_" + uuid.uuid4().hex[:10]
        outtmpl = os.path.join(SOURCES, vid + ".%(ext)s")
        # Prefer H.264 + AAC in MP4 so the browser preview always plays
        fmt = ("bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/"
               "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/"
               "b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b")
        title = {"t": ""}

        if yt_dlp:
            def hook(d):
                if d.get("status") == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    done = d.get("downloaded_bytes") or 0
                    pct = (done / total) if total else 0
                    update_job(jid, progress=round(pct * 0.95, 3),
                               message=f"Downloading… {pct*100:.0f}%")
                elif d.get("status") == "finished":
                    update_job(jid, message="Merging video + audio…")

            opts = {"format": fmt, "outtmpl": outtmpl, "merge_output_format": "mp4",
                    "noplaylist": True, "quiet": True, "no_warnings": True,
                    "progress_hooks": [hook]}
            cookies_browser = os.environ.get("YTDLP_COOKIES_BROWSER")  # e.g. chrome, edge, firefox
            if cookies_browser:
                opts["cookiesfrombrowser"] = (cookies_browser,)
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                title["t"] = info.get("title", "")
        else:
            exe = shutil.which("yt-dlp")
            if not exe:
                raise RuntimeError("yt-dlp is not installed. Run: pip install -U yt-dlp")
            cmd = [exe, "-f", fmt, "--merge-output-format", "mp4", "--no-playlist",
                   "--newline", "-o", outtmpl, url]
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                m = re.search(r"(\d+(?:\.\d+)?)%", line)
                if m:
                    pct = float(m.group(1)) / 100
                    update_job(jid, progress=round(pct * 0.95, 3), message=f"Downloading… {pct*100:.0f}%")
            if p.wait() != 0:
                raise RuntimeError("yt-dlp failed. Try: pip install -U yt-dlp")

        path = source_path(vid)
        if not path:
            raise RuntimeError("Download finished but no video file was found.")
        meta = probe(path)
        update_job(jid, status="done", progress=1.0, message="Loaded",
                   result={"source_id": vid, "title": title["t"],
                           "url": f"/media/{os.path.basename(path)}", **meta})
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "Sign in to confirm" in msg:
            msg += "  (Tip: set YTDLP_COOKIES_BROWSER=chrome before starting the app, or update yt-dlp.)"
        update_job(jid, status="error", error=msg, message="Failed")


@app.route("/api/youtube", methods=["POST"])
def load_youtube():
    url = (request.get_json(force=True) or {}).get("url", "").strip()
    if not re.match(r"^https?://", url):
        return jsonify({"error": "Paste a full YouTube link (https://…)"}), 400
    jid = new_job("download")
    threading.Thread(target=_ytdlp_worker, args=(jid, url), daemon=True).start()
    return jsonify({"job": jid})


@app.route("/api/upload_video", methods=["POST"])
def upload_video():
    f = request.files.get("video")
    if not f:
        return jsonify({"error": "No file"}), 400
    ext = os.path.splitext(f.filename or "")[1].lower() or ".mp4"
    vid = "up_" + uuid.uuid4().hex[:10]
    path = os.path.join(SOURCES, vid + ext)
    f.save(path)
    return jsonify({"source_id": vid, "title": os.path.splitext(f.filename or "")[0],
                    "url": f"/media/{os.path.basename(path)}", **probe(path)})


@app.route("/media/<path:name>")
def media(name):
    path = os.path.join(SOURCES, os.path.basename(name))
    if not os.path.exists(path):
        abort(404)
    return send_file(path, conditional=True)  # supports range requests for seeking


# ---------------------------------------------------------------- export
def _export_worker(jid, src, start, end, overlay_png, out_path, crf):
    try:
        ff = ffmpeg_bin()
        if not ff:
            raise RuntimeError("FFmpeg not found on PATH.")
        duration = max(0.1, end - start)
        vf = (f"[0:v]scale={VIDEO_W}:{VIDEO_H}:force_original_aspect_ratio=decrease:flags=lanczos,"
              f"pad={VIDEO_W}:{VIDEO_H}:(ow-iw)/2:(oh-ih)/2:color=black,"
              f"pad={CANVAS_W}:{CANVAS_H}:0:{VIDEO_Y}:color=black,setsar=1[v];"
              f"[v][1:v]overlay=0:0:format=auto,format=yuv420p[out]")
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error",
               "-ss", f"{start:.3f}", "-i", src, "-t", f"{duration:.3f}",
               "-loop", "1", "-i", overlay_png,
               "-filter_complex", vf, "-map", "[out]"]
        if has_audio(src):
            cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
                "-profile:v", "high", "-pix_fmt", "yuv420p",
                "-t", f"{duration:.3f}", "-shortest",
                "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", out_path]

        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in p.stdout:
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    t = int(line.split("=")[1]) / 1_000_000
                    pct = min(0.99, t / duration)
                    update_job(jid, progress=round(pct, 3), message=f"Rendering… {pct*100:.0f}%")
                except ValueError:
                    pass
        err = p.stderr.read()
        if p.wait() != 0:
            raise RuntimeError("FFmpeg error: " + err.strip()[-600:])
        name = os.path.basename(out_path)
        update_job(jid, status="done", progress=1.0, message="Done",
                   result={"file": name, "url": f"/exports/{name}",
                           "size_mb": round(os.path.getsize(out_path) / 1e6, 1)})
    except Exception as e:  # noqa: BLE001
        update_job(jid, status="error", error=str(e), message="Failed")
    finally:
        try:
            os.remove(overlay_png)
        except OSError:
            pass


@app.route("/api/export", methods=["POST"])
def export():
    body = request.get_json(force=True) or {}
    src = source_path(body.get("source_id", ""))
    if not src:
        return jsonify({"error": "Load a video first."}), 400
    try:
        start, end = float(body["start"]), float(body["end"])
    except (KeyError, ValueError):
        return jsonify({"error": "Bad start/end time."}), 400
    if end <= start:
        return jsonify({"error": "End time must be after start time."}), 400

    data_url = body.get("overlay", "")
    if not data_url.startswith("data:image/png;base64,"):
        return jsonify({"error": "Missing overlay image."}), 400
    overlay_png = os.path.join(DATA, f"overlay_{uuid.uuid4().hex[:8]}.png")
    with open(overlay_png, "wb") as f:
        f.write(base64.b64decode(data_url.split(",", 1)[1]))

    stamp = time.strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(EXPORTS, f"{safe_name(body.get('title'))}_{stamp}.mp4")
    crf = int(load_config().get("crf", 20))
    jid = new_job("export")
    threading.Thread(target=_export_worker,
                     args=(jid, src, start, end, overlay_png, out_path, crf), daemon=True).start()
    return jsonify({"job": jid})


@app.route("/exports/<path:name>")
def get_export(name):
    path = os.path.join(EXPORTS, os.path.basename(name))
    if not os.path.exists(path):
        abort(404)
    return send_file(path, as_attachment=request.args.get("dl") == "1", conditional=True)


@app.route("/api/job/<jid>")
def job(jid):
    with JOBS_LOCK:
        j = JOBS.get(jid)
        return (jsonify(j) if j else (jsonify({"error": "unknown job"}), 404))


if __name__ == "__main__":
    if not ffmpeg_bin():
        print("WARNING: FFmpeg was not found on PATH. Install it before exporting.", file=sys.stderr)
    port = int(os.environ.get("PORT", 5000))
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    print(f"Reels Maker running on http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)

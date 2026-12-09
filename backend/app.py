from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
import yt_dlp
import os
import re
import subprocess
import time
import threading
import traceback

app = Flask(__name__)

# 1. Trust Render's reverse proxy so rate-limiting tracks real client IPs
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# 2. Restrict CORS to your frontend domain (set FRONTEND_URL in Render env vars)
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:3000").rstrip("/")
CORS(app, resources={r"/*": {"origins": [FRONTEND_URL, "http://localhost:3000"]}})

# 3. IP-based rate limiter (in-memory, works cleanly with --workers 1)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["60 per hour"],
    storage_uri="memory://"
)

# 4. Prevent RAM crashes by allowing only 1 FFmpeg merge at a time
convert_semaphore = threading.Semaphore(1)

DOWNLOAD_DIR = "/tmp/converted"
deletion_schedule = {}
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

YOUTUBE_REGEX = re.compile(
    r'^(https?://)?(www\.|m\.|music\.)?(youtube\.com/(watch\?v=|shorts/|live/)|youtu\.be/)[\w-]{11}'
)
MAX_VIDEO_SECONDS = 1200  # 20 minutes max to protect free-tier disk/RAM


def get_base_ydl_opts():
    """Configure yt-dlp to use mobile Innertube clients (skips watch_html 429) and optional PROXY_URL."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "extractor_args": {
            "youtube": {
                "player_client": ["android", "ios"]
            }
        },
    }
    proxy_url = os.environ.get("PROXY_URL", "").strip()
    if proxy_url:
        opts["proxy"] = proxy_url
    return opts


def cleanup_converted_files(interval=60):
    while True:
        now = time.time()
        expired = []
        for filename, created_at in list(deletion_schedule.items()):
            if now - created_at > 1800:
                file_path = os.path.join(DOWNLOAD_DIR, filename)
                if os.path.exists(file_path):
                    try:
                        os.remove(file_path)
                    except Exception:
                        pass
                expired.append(filename)
        for filename in expired:
            deletion_schedule.pop(filename, None)
        time.sleep(interval)


threading.Thread(target=cleanup_converted_files, daemon=True).start()


@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({"error": "Too many requests. Please slow down and try again later."}), 429


@app.route('/checkpoint', methods=['POST'])
@limiter.limit("15 per minute")
def checkpoint():
    data = request.get_json(silent=True)
    link = (data or {}).get('link', '').strip()

    if not link or not YOUTUBE_REGEX.match(link):
        return jsonify({"error": "Invalid YouTube URL"}), 400

    try:
        with yt_dlp.YoutubeDL(get_base_ydl_opts()) as ydl:
            info = ydl.extract_info(link, download=False)

        duration = info.get("duration") or 0
        if duration > MAX_VIDEO_SECONDS:
            return jsonify({"error": "Video exceeds the 20-minute limit."}), 400

        formats = info.get("formats") or []
        # Sort highest resolution first so deduplication picks the best bitrate per resolution
        video_formats = sorted(
            [
                f for f in formats
                if f.get("ext") == "mp4"
                and f.get("vcodec") not in (None, "none")
                and f.get("acodec") in (None, "none")
                and (f.get("height") or 0) <= 720
                and (f.get("height") or 0) > 0
            ],
            key=lambda f: (f.get("height") or 0, f.get("tbr") or 0),
            reverse=True,
        )

        qualities = []
        seen = set()
        for f in video_formats:
            height = f.get("height")
            res = f"{height}p"
            if res not in seen:
                seen.add(res)
                size_bytes = f.get("filesize") or f.get("filesize_approx")
                qualities.append({
                    "quality": res,
                    "filesize_mb": round(size_bytes / (1024 * 1024), 2) if size_bytes else None,
                    "itag": f.get("format_id"),
                    "type": "video/mp4",
                    "is_audio": False,
                })

        return jsonify({
            "title": info.get("title", "YouTube Video"),
            "length": duration,
            "author": info.get("uploader") or info.get("channel") or "Unknown",
            "qualities": qualities,
            "thumbnail_url": info.get("thumbnail")
        })
    except Exception as e:
        print(f"[YouTube Error] {type(e).__name__}: {e}")
        traceback.print_exc()
        return jsonify({"error": f"YouTube error: {type(e).__name__}"}), 500


@app.route('/convert', methods=['POST'])
@limiter.limit("3 per minute; 15 per hour")
def convert():
    data = request.get_json(silent=True)
    link = (data or {}).get('link', '').strip()
    itag = (data or {}).get('itag')

    if not link or not YOUTUBE_REGEX.match(link) or not itag:
        return jsonify({"error": "Invalid parameters"}), 400

    # Reject immediately if another conversion is currently occupying RAM
    if not convert_semaphore.acquire(blocking=False):
        return jsonify({"error": "Server is busy converting another video. Try again in a few seconds."}), 503

    try:
        with yt_dlp.YoutubeDL(get_base_ydl_opts()) as ydl:
            info = ydl.extract_info(link, download=False)

        duration = info.get("duration") or 0
        if duration > MAX_VIDEO_SECONDS:
            return jsonify({"error": "Video exceeds the 20-minute limit."}), 400

        title = info.get("title", "video")
        safe_title = re.sub(r'[^a-zA-Z0-9_-]', '_', title)[:50]
        unique_prefix = f"{int(time.time())}_{safe_title}"
        video_path = os.path.join(DOWNLOAD_DIR, f"{unique_prefix}_video.mp4")
        audio_path = os.path.join(DOWNLOAD_DIR, f"{unique_prefix}_audio.m4a")
        output_filename = f"{unique_prefix}_merged.mp4"
        output_path = os.path.join(DOWNLOAD_DIR, output_filename)

        # Download selected video stream (format_id / itag)
        video_opts = get_base_ydl_opts()
        video_opts.update({
            "format": str(itag),
            "outtmpl": video_path,
        })
        with yt_dlp.YoutubeDL(video_opts) as ydl:
            ydl.download([link])

        # Download best m4a/aac audio stream
        audio_opts = get_base_ydl_opts()
        audio_opts.update({
            "format": "bestaudio[ext=m4a]/bestaudio",
            "outtmpl": audio_path,
        })
        with yt_dlp.YoutubeDL(audio_opts) as ydl:
            ydl.download([link])

        if not os.path.exists(video_path) or not os.path.exists(audio_path):
            return jsonify({"error": "Streams not found"}), 404

        command = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-i", audio_path,
            "-c:v", "copy",
            "-c:a", "aac",
            output_path
        ]
        subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        os.remove(video_path)
        os.remove(audio_path)

        host = request.host_url.rstrip('/')
        download_url = f"{host}/static/converted/{output_filename}"
        deletion_schedule[output_filename] = time.time()

        return jsonify({
            "message": "Conversion successful",
            "download_url": download_url
        })
    except Exception as e:
        print(f"[YouTube Error] {type(e).__name__}: {e}")
        traceback.print_exc()
        return jsonify({"error": f"YouTube error: {type(e).__name__}"}), 500
    finally:
        convert_semaphore.release()


@app.route('/static/converted/<path:filename>')
@limiter.limit("20 per minute")
def download_file(filename):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
import yt_dlp
import base64
import os
import re
import time
import threading
import traceback

app = Flask(__name__)

# 1. Trust Render's reverse proxy so rate-limiting tracks real client IPs
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# 2. Restrict CORS to your frontend domain
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:3000").rstrip("/")
CORS(
    app,
    resources={r"/*": {"origins": [FRONTEND_URL, "http://localhost:3000"]}},
    allow_headers=["Content-Type", "X-API-Key"]
)

# 3. IP-based rate limiter
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["60 per hour"],
    storage_uri="memory://"
)

# 4. Prevent RAM crashes by allowing only 1 conversion at a time
convert_semaphore = threading.Semaphore(1)

DOWNLOAD_DIR = "/tmp/converted"
COOKIE_FILE_PATH = "/tmp/youtube_cookies.txt"
API_SECRET = os.environ.get("KONPERTERYT_API_SECRET", "").strip()
deletion_schedule = {}
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

YOUTUBE_REGEX = re.compile(
    r'^(https?://)?(www\.|m\.|music\.)?(youtube\.com/(watch\?v=|shorts/|live/)|youtu\.be/)[\w-]{11}'
)
MAX_VIDEO_SECONDS = 1200  # 20 minutes max


def setup_cookies():
    """Decode base64 cookies from Render env var into a restricted cookies.txt file."""
    b64_cookies = os.environ.get("YOUTUBE_COOKIES_B64", "").strip()
    if b64_cookies and not os.path.exists(COOKIE_FILE_PATH):
        try:
            with open(COOKIE_FILE_PATH, "wb") as f:
                f.write(base64.b64decode(b64_cookies))
            os.chmod(COOKIE_FILE_PATH, 0o600)
        except Exception as e:
            print(f"[Cookie Setup Error] {e}")
    return COOKIE_FILE_PATH if os.path.exists(COOKIE_FILE_PATH) else None


def get_base_ydl_opts():
    """Configure yt-dlp with burner cookies and browser headers to bypass bot detection."""
    cookie_path = setup_cookies()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "geo_bypass": True,
        "nocheckcertificate": True,
        "sleep_interval_requests": 1,
        "extractor_args": {
            "youtube": {
                "player_client": ["tv_embedded", "web"],
                "player_skip": ["webpage", "configs"],
            }
        },
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        },
    }
    if cookie_path:
        opts["cookiefile"] = cookie_path
    return opts


def cleanup_converted_files(interval=60):
    while True:
        now = time.time()
        expired = []
        for filename, created_at in list(deletion_schedule.items()):
            # Delete after 10 minutes (600s) to preserve free-tier disk space
            if now - created_at > 600:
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


@app.before_request
def require_api_key():
    """Block unauthorized requests if API_SECRET is configured."""
    if request.method == "OPTIONS" or request.path.startswith("/static/converted/"):
        return
    if API_SECRET and request.headers.get("X-API-Key") != API_SECRET:
        return jsonify({"error": "Unauthorized"}), 401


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
        video_formats = sorted(
            [
                f for f in formats
                if f.get("ext") == "mp4"
                and f.get("vcodec") not in (None, "none")
                and f.get("acodec") in (None, "none")
                and 0 < (f.get("height") or 0) <= 720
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
    title = (data or {}).get('title', 'video')

    if not link or not YOUTUBE_REGEX.match(link) or not itag:
        return jsonify({"error": "Invalid parameters"}), 400

    if not convert_semaphore.acquire(blocking=False):
        return jsonify({"error": "Server is busy converting another video. Try again in a few seconds."}), 503

    try:
        safe_title = re.sub(r'[^a-zA-Z0-9_-]', '_', str(title))[:50]
        unique_prefix = f"{int(time.time())}_{safe_title}"
        output_filename = f"{unique_prefix}_merged.mp4"
        output_path = os.path.join(DOWNLOAD_DIR, output_filename)

        # Download selected video + best audio and merge via FFmpeg in one pass
        merged_opts = get_base_ydl_opts()
        merged_opts.update({
            "format": f"{itag}+bestaudio[ext=m4a]/bestaudio",
            "merge_output_format": "mp4",
            "outtmpl": output_path,
            "match_filter": yt_dlp.utils.match_filter_func(f"duration <= {MAX_VIDEO_SECONDS}"),
        })

        with yt_dlp.YoutubeDL(merged_opts) as ydl:
            ydl.download([link])

        if not os.path.exists(output_path):
            return jsonify({"error": "Conversion failed or video exceeded 20 minutes."}), 400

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
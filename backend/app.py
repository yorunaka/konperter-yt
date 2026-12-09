from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
from pytubefix import YouTube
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
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:3000")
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
    r'^(https?://)?(www\.)?(youtube\.com/(watch\?v=|shorts/)|youtu\.be/)[\w-]{11}'
)
MAX_VIDEO_SECONDS = 1200  # 20 minutes max to protect free-tier disk/RAM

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
    
    def get_youtube(link):
        clients = ['ANDROID_VR', 'IOS', 'TV_EMBED', 'WEB']
        last_err = None
        for client in clients:
            try:
                yt = YouTube(link, client=client)
                # Trigger metadata fetch to verify this client isn't 429-blocked
                _ = yt.title
                return yt
            except Exception as e:
                print(f"[Client {client} failed] {type(e).__name__}: {e}")
                last_err = e
        raise last_err

    try:
        yt = get_youtube(link)
        if yt.length and yt.length > MAX_VIDEO_SECONDS:
            return jsonify({"error": "Video exceeds the 20-minute limit."}), 400

        qualities = []
        seen = set()
        streams = yt.streams.filter(adaptive=True, file_extension='mp4').order_by('resolution').desc()

        for stream in streams:
            res = stream.resolution
            if res and int(res.replace("p", "")) <= 720 and res not in seen:
                seen.add(res)
                qualities.append({
                    "quality": res,
                    "filesize_mb": round(stream.filesize / (1024 * 1024), 2) if stream.filesize else None,
                    "itag": stream.itag,
                    "type": stream.mime_type,
                    "is_audio": stream.includes_audio_track,
                })
        return jsonify({
            "title": yt.title,
            "length": yt.length,
            "author": yt.author,
            "qualities": qualities,
            "thumbnail_url": yt.thumbnail_url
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

    def get_youtube(link):
        clients = ['ANDROID_VR', 'IOS', 'TV_EMBED', 'WEB']
        last_err = None
        for client in clients:
            try:
                yt = YouTube(link, client=client)
                # Trigger metadata fetch to verify this client isn't 429-blocked
                _ = yt.title
                return yt
            except Exception as e:
                print(f"[Client {client} failed] {type(e).__name__}: {e}")
                last_err = e
        raise last_err
    
    try:
        yt = get_youtube(link)
        if yt.length and yt.length > MAX_VIDEO_SECONDS:
            return jsonify({"error": "Video exceeds the 20-minute limit."}), 400

        video_stream = yt.streams.get_by_itag(int(itag))
        audio_stream = yt.streams.filter(only_audio=True, file_extension='mp4').order_by('abr').desc().first()

        if not video_stream or not audio_stream:
            return jsonify({"error": "Streams not found"}), 404

        safe_title = re.sub(r'[^a-zA-Z0-9_-]', '_', yt.title)[:50]
        unique_prefix = f"{int(time.time())}_{safe_title}"
        video_path = os.path.join(DOWNLOAD_DIR, f"{unique_prefix}_video.mp4")
        audio_path = os.path.join(DOWNLOAD_DIR, f"{unique_prefix}_audio.mp4")
        output_filename = f"{unique_prefix}_merged.mp4"
        output_path = os.path.join(DOWNLOAD_DIR, output_filename)

        video_stream.download(output_path=DOWNLOAD_DIR, filename=os.path.basename(video_path))
        audio_stream.download(output_path=DOWNLOAD_DIR, filename=os.path.basename(audio_path))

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
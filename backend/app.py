from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from pytubefix import YouTube
import os
import subprocess
import time
import threading


app = Flask(__name__)
CORS(app)
DOWNLOAD_DIR = os.path.join(app.root_path, "static", "converted")
deletion_schedule = {}
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

@app.route('/checkpoint', methods=['POST'])
def checkpoint():
    data = request.get_json(silent=True)
    if not data or 'link' not in data:
        return jsonify({"error": "No link provided"}), 400

    link = data['link']
    try:
        yt = YouTube(link)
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
        return jsonify({"error": str(e)}), 500

@app.route('/convert', methods=['POST'])
def convert():
    data = request.json
    if not data or 'link' not in data or 'itag' not in data:
        return jsonify({"error": "Missing parameters"}), 400

    link = data['link']
    itag = int(data['itag'])

    try:
        yt = YouTube(link)
        video_stream = yt.streams.get_by_itag(itag)
        audio_stream = yt.streams.filter(only_audio=True, file_extension='mp4').order_by('abr').desc().first()

        if not video_stream or not audio_stream:
            return jsonify({"error": "Streams not found"}), 404

        base_filename = yt.title.replace(" ", "_").replace("/", "_")
        video_path = os.path.join(DOWNLOAD_DIR, f"{base_filename}_video.mp4")
        audio_path = os.path.join(DOWNLOAD_DIR, f"{base_filename}_audio.mp4")
        output_path = os.path.join(DOWNLOAD_DIR, f"{base_filename}_merged.mp4")

        video_stream.download(output_path=DOWNLOAD_DIR, filename=os.path.basename(video_path))
        audio_stream.download(output_path=DOWNLOAD_DIR, filename=os.path.basename(audio_path))

        # Merge using ffmpeg
        command = [
            "ffmpeg", "-y",
            "-i", video_path,
            "-i", audio_path,
            "-c:v", "copy",
            "-c:a", "aac",
            "-strict", "experimental",
            output_path
        ]
        subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        # Clean up raw files
        os.remove(video_path)
        os.remove(audio_path)

        download_url = f"http://127.0.0.1:5000/static/converted/{os.path.basename(output_path)}"
        deletion_schedule[os.path.basename(output_path)] = time.time()
        return jsonify({
            "message": "Conversion successful",
            "download_url": download_url
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/static/converted/<path:filename>')
def download_file(filename):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)

def cleanup_converted_files(interval=60):
    while True:
        now = time.time()
        expired = []
        for filename, created_at in deletion_schedule.items():
            if now - created_at > 3600:  # 1 hour
                file_path = os.path.join(DOWNLOAD_DIR, filename)
                if os.path.exists(file_path):
                    try:
                        os.remove(file_path)
                        print(f"[Cleanup] Deleted: {filename}")
                    except Exception as e:
                        print(f"[Cleanup Error] {e}")
                expired.append(filename)
        for filename in expired:
            deletion_schedule.pop(filename, None)
        time.sleep(interval)

if __name__ == '__main__':
    threading.Thread(target=cleanup_converted_files, daemon=True).start()
    app.run(debug=True)


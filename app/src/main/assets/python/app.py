#!/usr/bin/env python3
# app.py -- Smart Cut local web UI (stdlib HTTP server, works on Android with Chaquopy)
# Runs on http://127.0.0.1:8080. Uses only Python standard library.
import json
import os
import shutil
import subprocess
import tempfile
import threading
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

# Android-specific paths
try:
    import android.content.Context as AndroidContext
    # Running in Chaquopy on Android
    import com.chaquo.python.Python as Python
    ANDROID = True
except ImportError:
    ANDROID = False

if ANDROID:
    # Get Android context for file paths
    py = Python.getInstance()
    context = py.getModule("com.chaquo.python.Python").getPlatform().getApplicationContext()
    APP_DIR = context.getFilesDir().getAbsolutePath() + "/python"
    DEFAULT_VIDEO_DIR = "/storage/emulated/0/DCIM/Reels"
    DOWNLOAD_DIR = "/sdcard/Download"
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    DEFAULT_VIDEO_DIR = "/storage/emulated/0/DCIM/Reels"
    DOWNLOAD_DIR = "/sdcard/Download"

HOST, PORT = "127.0.0.1", 8080
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}

# Global server instance for shutdown
_server_instance = None
_server_thread = None

# ---------------------------------------------------------------- helpers
def list_videos(directory):
    files = []
    if os.path.isdir(directory):
        for root, _dirs, names in os.walk(directory):
            for name in sorted(names):
                if os.path.splitext(name)[1].lower() in VIDEO_EXTS:
                    p = os.path.join(root, name)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    files.append({"name": name, "path": p, "size": st.st_size})
    files.sort(key=lambda f: f["name"].lower())
    return files

def _html_attr(s):
    s = s.replace("&", "&")
    s = s.replace('"', """)
    s = s.replace("<", "<")
    s = s.replace(">", ">")
    return s

def _js_str(s):
    return s.replace("\\", "\\\\").replace("'", "\\'")

def render_index_html():
    videos = list_videos(DEFAULT_VIDEO_DIR)
    options = []
    for v in videos:
        path = v["path"]
        name = v["name"]
        size_kb = round(v["size"] / 1024)
        path_h, name_h = _html_attr(path), _html_attr(name)
        options.append(
            '<option value="{}" style="background:#0f172a;color:#e2e8f0">'
            '{} ({} KB)</option>'.format(path_h, name_h, size_kb)
        )
    selected_path = videos[0]["path"] if videos else ""
    html_path = os.path.join(APP_DIR, "index.html")
    try:
        with open(html_path, "r") as f:
            html = f.read()
    except FileNotFoundError:
        # Fallback: create minimal HTML
        html = """<!DOCTYPE html><html><body><h1>Smart Cut</h1><p>index.html not found</p></body></html>"""
    html = html.replace("__VIDEO_OPTIONS__", "\n".join(options))
    html = html.replace("__SELECTED_PATH__", _html_attr(selected_path))
    return html

# Live export progress (keyed by output basename) -> {"pct": 0-100, "msg": str}
EXPORT_PROGRESS = {}
EXPORT_PROGRESS_LOCK = threading.Lock()
# Completed export results (keyed by output basename) -> {"ok", "output", "size", "download_copy", "error"}
EXPORT_RESULTS = {}
EXPORT_RESULTS_LOCK = threading.Lock()

def _set_progress(key, pct, msg=""):
    with EXPORT_PROGRESS_LOCK:
        EXPORT_PROGRESS[key] = {"pct": pct, "msg": msg}

def run_analyzer(input_path, silence_thresh, singing_thresh, motovlog=False):
    timeline_path = os.path.join(tempfile.gettempdir(),
                                 "timeline_{}.json".format(os.path.basename(input_path)))
    import analyzer
    return analyzer.analyze(input_path, timeline_path,
                            silence_thresh=silence_thresh,
                            singing_thresh=singing_thresh,
                            motovlog=motovlog), timeline_path

def run_editor(input_path, timeline_path, output_path, copy=False):
    import editor
    kept = json.load(open(timeline_path))["kept_segments"]
    editor.segment_video(input_path, kept, output_path, reencode=not copy)

def run_export_job(vid, timeline_path, out_path, key, copy=False):
    try:
        _set_progress(key, 5, "Starting export...")
        run_editor(vid, timeline_path, out_path, copy=copy)
        _set_progress(key, 90, "Finalizing output...")
        size_kb = 0
        dl_copy = None
        try:
            size_kb = os.path.getsize(out_path) / 1024.0
        except OSError:
            pass
        try:
            dl_copy = os.path.join(DOWNLOAD_DIR, os.path.basename(out_path))
            shutil.copy2(out_path, dl_copy)
        except Exception:
            dl_copy = None
        with EXPORT_RESULTS_LOCK:
            EXPORT_RESULTS[key] = {"ok": True, "output": out_path,
                                   "size": size_kb, "download_copy": dl_copy}
        _set_progress(key, 100, "Export complete")
    except Exception as e:
        with EXPORT_RESULTS_LOCK:
            EXPORT_RESULTS[key] = {"ok": False, "error": str(e)}
        _set_progress(key, 100, "Export failed: " + str(e))

def ffprobe_duration(path):
    import subprocess
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", path],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())

def send_json(handler, code, obj):
    body = json.dumps(obj).encode()
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(body)

def send_html(handler, html):
    body = html.encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)

# ------------------------------------------------------------ multipart
def parse_multipart(handler):
    ctype = handler.headers.get("Content-Type", "")
    if not ctype.startswith("multipart/form-data"):
        return {}, {}
    boundary = ctype.split("boundary=")[-1].strip().encode()
    if not boundary:
        return {}, {}
    length = int(handler.headers.get("Content-Length", 0))
    body = handler.rfile.read(length)
    parts = body.split(b"--" + boundary)
    fields, files = {}, {}
    for part in parts:
        if part.strip() in (b"", b"--"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if b"\r\n\r\n" not in part:
            continue
        head, _, data = part.partition(b"\r\n\r\n")
        head_text = head.decode("utf-8", "replace")
        name = None
        filename = None
        for token in head_text.split(";"):
            token = token.strip()
            if token.startswith("name="):
                name = token.split("=", 1)[1].strip().strip('"')
            elif token.startswith("filename="):
                filename = token.split("=", 1)[1].strip().strip('"')
        if data.endswith(b"\r\n"):
            data = data[:-2]
        if filename:
            files[name] = (filename, data)
        elif name is not None:
            fields[name] = data.decode("utf-8", "replace")
    return fields, files

# ----------------------------------------------------------- handler
class Handler(BaseHTTPRequestHandler):
    server_version = "SmartCut/1.0"

    def log_message(self, *args):
        pass  # quiet unless needed

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            send_html(self, render_index_html())
        elif path == "/api/videos":
            qs = parse_qs(parsed.query)
            directory = qs.get("directory", [DEFAULT_VIDEO_DIR])[0]
            directory = unquote(directory)
            send_json(self, 200, {"videos": list_videos(directory)})
        elif path.startswith("/api/download/"):
            name = os.path.basename(unquote(path[len("/api/download/"):]))
            fp = os.path.join(DEFAULT_VIDEO_DIR, name)
            if os.path.isfile(fp):
                with open(fp, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", 'attachment; filename="{}"'.format(name))
                self.end_headers()
                self.wfile.write(data)
            else:
                send_json(self, 404, {"error": "not found"})
        elif path == "/api/export/progress":
            qs = parse_qs(parsed.query)
            key = qs.get("key", [""])[0]
            with EXPORT_PROGRESS_LOCK:
                send_json(self, 200, EXPORT_PROGRESS.get(key, {"pct": 0, "msg": ""}))
        elif path == "/api/export/result":
            qs = parse_qs(parsed.query)
            key = qs.get("key", [""])[0]
            with EXPORT_RESULTS_LOCK:
                send_json(self, 200, EXPORT_RESULTS.get(key, {"ok": False, "error": "not found"}))
        else:
            send_json(self, 404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/upload":
                fields, files = parse_multipart(self)
                if "file" not in files:
                    send_json(self, 400, {"error": "no file"})
                    return
                filename, data = files["file"]
                dest = os.path.join(DEFAULT_VIDEO_DIR, filename)
                with open(dest, "wb") as f:
                    f.write(data)
                send_json(self, 200, {"ok": True, "path": dest, "name": filename})

            elif path == "/api/analyze":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                j = json.loads(body)
                vid = j.get("path")
                st = float(j.get("silence_thresh", 0.5))
                sh = float(j.get("singing_thresh", 0.5))
                motovlog = bool(j.get("motovlog", False))
                if not vid or not os.path.exists(vid):
                    send_json(self, 400, {"error": "file not found"})
                    return
                tl, _ = run_analyzer(vid, st, sh, motovlog)
                send_json(self, 200, tl)

            elif path == "/api/agent":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                j = json.loads(body)
                instr = j.get("instruction", "")
                print("[agent] instruction:", instr, flush=True)
                import editor
                params = editor.agent_params(instr)
                print("[agent] result:", params, flush=True)
                send_json(self, 200, params)

            elif path == "/api/export":
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)
                j = json.loads(body)
                vid = j.get("path")
                timeline = j.get("timeline")
                copy = bool(j.get("copy", False))
                if not vid or not timeline:
                    send_json(self, 400, {"error": "missing path or timeline"})
                    return
                kept = timeline.get("kept_segments", [])
                if not kept:
                    send_json(self, 400, {"error": "no kept segments"})
                    return
                out_name = os.path.splitext(os.path.basename(vid))[0] + "_speech_cut.mp4"
                out_path = os.path.join(DEFAULT_VIDEO_DIR, out_name)
                key = os.path.basename(out_path)
                tmp_tl = os.path.join(tempfile.gettempdir(),
                                      "export_tl_{}.json".format(os.path.basename(vid)))
                with open(tmp_tl, "w") as f:
                    json.dump(timeline, f)
                with EXPORT_PROGRESS_LOCK:
                    EXPORT_PROGRESS[key] = {"pct": 0, "msg": "queued"}
                with EXPORT_RESULTS_LOCK:
                    EXPORT_RESULTS.pop(key, None)
                t = threading.Thread(target=run_export_job,
                                     args=(vid, tmp_tl, out_path, key, copy),
                                     daemon=True)
                t.start()
                send_json(self, 200, {"ok": True, "key": key, "output": out_path,
                                      "message": "export started"})
            else:
                send_json(self, 404, {"error": "not found"})
        except Exception as e:
            send_json(self, 500, {"error": str(e)})

# ----------------------------------------------------------- server control
def run_server():
    """Entry point for the background thread."""
    global _server_instance
    try:
        os.makedirs(DEFAULT_VIDEO_DIR, exist_ok=True)
    except OSError:
        pass
    _server_instance = ThreadingHTTPServer((HOST, PORT), Handler)
    print("Smart Cut UI: http://{}:{}".format(HOST, PORT))
    _server_instance.serve_forever()

def shutdown_server():
    """Call this to stop the server."""
    global _server_instance
    if _server_instance:
        _server_instance.shutdown()
        _server_instance.server_close()

# Allow running directly for testing
if __name__ == "__main__":
    run_server()
#!/usr/bin/env python3
"""Local photo-to-animated-ASCII studio. Opens a browser UI on localhost."""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageOps, UnidentifiedImageError


HERE = Path(__file__).resolve().parent
WORK = HERE.parent / "work" / "ascii-studio"
GENERATED = HERE / "generated"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 50_000_000
WORK.mkdir(parents=True, exist_ok=True)
GENERATED.mkdir(parents=True, exist_ok=True)

uploads: dict[str, tuple[Path, str]] = {}
jobs: dict[str, dict[str, Path | str]] = {}
render_lock = threading.Lock()
live_process: subprocess.Popen | None = None


def settings(payload: dict) -> dict:
    photo_id = str(payload.get("photo_id", ""))
    if photo_id not in uploads:
        raise ValueError("Choose a photo first.")
    mode = str(payload.get("mode", "auto"))
    palette = str(payload.get("palette", "ember"))
    if mode not in {"auto", "photo", "cutout"}:
        raise ValueError("Invalid image mode.")
    if palette not in {"ember", "violet", "ice", "gold"}:
        raise ValueError("Invalid particle color.")
    title = str(payload.get("title", ""))[:64].strip() or "ANIMATED ASCII"
    return {
        "photo_id": photo_id,
        "mode": mode,
        "palette": palette,
        "title": title,
        "zoom": max(0.75, min(1.6, float(payload.get("zoom", 1.0)))),
        "seconds": max(2, min(8, int(payload.get("seconds", 4)))),
        "gif_width": min((640, 960, 1280), key=lambda n: abs(n - int(payload.get("gif_width", 960)))),
    }


def engine_command(s: dict) -> list[str]:
    source = uploads[s["photo_id"]][0]
    return [
        sys.executable, str(HERE / "ascii_engine.py"), str(source),
        "--title", s["title"], "--mode", s["mode"],
        "--palette", s["palette"], "--zoom", str(s["zoom"]), "--fps", "24",
    ]


class Handler(BaseHTTPRequestHandler):
    server_version = "ASCIIStudio/1.0"

    def log_message(self, format_string: str, *args) -> None:
        print(format_string % args, flush=True)

    def json_response(self, status: int, value: dict) -> None:
        data = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def file_response(self, path: Path, content_type: str, download_name: str | None = None) -> None:
        if not path.is_file():
            self.json_response(404, {"error": "File not found."})
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Cache-Control", "no-store")
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        with path.open("rb") as source:
            while chunk := source.read(1024 * 256):
                self.wfile.write(chunk)

    def body(self, limit: int = 100_000) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > limit:
            raise ValueError("The request is empty or too large.")
        return self.rfile.read(length)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/studio.html"}:
            self.file_response(HERE / "studio.html", "text/html; charset=utf-8")
        elif parsed.path == "/api/demo":
            self.file_response(HERE / "ascii_preview.gif", "image/gif")
        elif parsed.path == "/api/health":
            self.json_response(200, {"status": "ready"})
        elif match := re.fullmatch(r"/api/file/([0-9a-f]{12})\.(gif|png)", parsed.path):
            job_id, ext = match.groups()
            job = jobs.get(job_id)
            if not job:
                self.json_response(404, {"error": "Result not found."})
                return
            name = re.sub(r"[^A-Za-z0-9_-]+", "-", str(job["name"]))[:48] or "photo"
            download = parse_qs(parsed.query).get("download") == ["1"]
            filename = f"{name}-animated-ascii.{ext}" if download else None
            self.file_response(job[ext], "image/gif" if ext == "gif" else "image/png", filename)
        else:
            self.json_response(404, {"error": "Not found."})

    def do_POST(self) -> None:
        try:
            if self.path == "/api/upload":
                self.upload()
            elif self.path == "/api/render":
                self.render()
            elif self.path == "/api/live":
                self.live()
            else:
                self.json_response(404, {"error": "Not found."})
        except (ValueError, UnidentifiedImageError, OSError) as exc:
            self.json_response(400, {"error": str(exc)})
        except subprocess.TimeoutExpired:
            self.json_response(504, {"error": "Rendering took too long. Try a shorter animation."})
        except Exception as exc:
            print(f"Server error: {exc!r}", flush=True)
            self.json_response(500, {"error": "The render failed. See the application log."})

    def upload(self) -> None:
        raw = self.body(MAX_UPLOAD_BYTES)
        try:
            with Image.open(io.BytesIO(raw)) as source:
                source.load()
                image = ImageOps.exif_transpose(source)
                image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
                image = image.convert("RGBA")
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("Choose a supported photo (PNG, JPG, WebP, BMP, or TIFF).") from exc
        photo_id = uuid.uuid4().hex[:12]
        path = WORK / f"{photo_id}.png"
        image.save(path)
        name = self.headers.get("X-Photo-Name", "photo")
        name = Path(name).stem[:64]
        uploads[photo_id] = (path, name)
        self.json_response(200, {"photo_id": photo_id, "width": image.width, "height": image.height})

    def render(self) -> None:
        payload = json.loads(self.body().decode("utf-8"))
        s = settings(payload)
        job_id = uuid.uuid4().hex[:12]
        gif_path = GENERATED / f"{job_id}.gif"
        png_path = GENERATED / f"{job_id}.png"
        command = engine_command(s) + [
            "--headless", "--seconds", str(s["seconds"]),
            "--gif", str(gif_path), "--gif-width", str(s["gif_width"]),
            "--screenshot", str(png_path),
        ]
        with render_lock:
            completed = subprocess.run(command, capture_output=True, text=True,
                                       timeout=90, check=False)
        if completed.returncode != 0 or not gif_path.is_file():
            print(completed.stdout, completed.stderr, flush=True)
            raise RuntimeError("Renderer did not produce an animation.")
        jobs[job_id] = {"gif": gif_path, "png": png_path, "name": uploads[s["photo_id"]][1]}
        self.json_response(200, {
            "job_id": job_id,
            "gif": f"/api/file/{job_id}.gif",
            "png": f"/api/file/{job_id}.png",
        })

    def live(self) -> None:
        global live_process
        payload = json.loads(self.body().decode("utf-8"))
        s = settings(payload)
        if live_process and live_process.poll() is None:
            live_process.terminate()
            try:
                live_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                live_process.kill()
        command = engine_command(s) + ["--fullscreen"]
        live_process = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
        self.json_response(200, {"status": "playing"})


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    print(f"ASCII Studio: {url}", flush=True)
    def open_browser() -> None:
        try:
            if not webbrowser.open_new_tab(url):
                print(f"Open this address in a browser: {url}", flush=True)
        except Exception:
            print(f"Open this address in a browser: {url}", flush=True)

    threading.Timer(0.5, open_browser).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if live_process and live_process.poll() is None:
            live_process.terminate()


if __name__ == "__main__":
    main()

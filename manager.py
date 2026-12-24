#!/usr/bin/env python3
"""Local StepMania Video Manager. Requires Python 3.10+, ffmpeg and ffprobe."""
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from typing import NamedTuple
from urllib.parse import quote
import updates

from catalog import Catalog, ROOTS, digest, local_file, playback, read_chart, suffix
import chartedit
import install
import noteskin
import steps
from media import MAX_FILE, Media, search, video_id, youtube_quality

WEB = Path(__file__).resolve().parent / "web"
# Two browser entry points. Keep the editor and its tab controls in one
# response, and only send the large Footnotes runtime when a chart needs it.
EDITOR_SCRIPTS = ("app.js", "timing.js", "noteskin.js", "field.js", "preview.js", "chart-editor.js", "update.js")
WORKER_SCRIPTS = ("timing.js", "stage.js", "footnotes/dancer.js", "dance-worker.js")
DEFAULT_FOOTING = {
    "style": "Minimal effort",
    "moves": {"swing": "default", "crossed": "default", "bracket": "exclude"},
}


class PreparedClip(NamedTuple):
    song_id: str
    stamp: str
    key: str
    details: dict
    download: str | None = None


def _filename_part(text, limit):
    # Leave space for the extension and browser duplicate suffixes. Bound the
    # UTF-8 size too, so long non-Latin names work on both Windows and Linux.
    text = re.sub(r'[\s\x00-\x1f\x7f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]+', " ", text)
    return text.lstrip(" .").encode("utf-8")[:limit].decode("utf-8", "ignore").rstrip(" .")


def _movie_stem(song):
    artist = _filename_part(song["artist"], 80)
    title = _filename_part(song["title"], 200) or _filename_part(song["path"].rsplit("/", 1)[-1], 200)
    title = title or "Background"
    return _filename_part(f"{artist} - {title}", 200) if artist else title


def mp4_filename(song, library=()):
    """Name a browser download without changing the cache or installed movie."""
    stem = _movie_stem(song)
    key = stem.casefold()
    matches = [s for s in library if s["id"] != song["id"] and _movie_stem(s).casefold() == key]
    if matches:
        pack = _filename_part(song["pack"], 48)
        label = pack
        same_pack = [s for s in matches if _filename_part(s["pack"], 48).casefold() == pack.casefold()]
        if same_pack:
            folder = _filename_part(song["path"].rsplit("/", 1)[-1], 60)
            # Distinct folders can look identical after trimming or case folding.
            twins = [s for s in same_pack
                     if _filename_part(s["path"].rsplit("/", 1)[-1], 60).casefold() == folder.casefold()]
            if twins:
                number = 1 + sum(s["path"] < song["path"] for s in twins)
                label = f"{pack} #{number}"
            else:
                label = f"{pack} - {folder}"
        stem = _filename_part(stem, 197 - len(label.encode())) + f" [{label}]"
    if re.fullmatch(r"(?i)CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", stem.partition(".")[0].rstrip()):
        stem = "_" + stem
    return stem + ".mp4"


def validate_footing(data):
    styles = ("Minimal effort", "Free style", "Natural", "Alternating")
    choices = ("default", "allow", "exclude")
    moves = data.get("moves") if isinstance(data, dict) else None
    if (not isinstance(moves, dict) or data.get("style") not in styles
            or moves.get("swing") not in choices or moves.get("crossed") not in choices
            or moves.get("bracket") not in ("allow", "exclude")):
        raise ValueError("Choose a supported Footnotes style and move preferences.")
    return {"style": data["style"], "moves": {key: moves[key] for key in DEFAULT_FOOTING["moves"]}}


def browser_script(files):
    return b"\n".join((WEB / name).read_bytes() for name in files)


def prune(cache):
    # Thumbnails and the small catalog persist across sessions. Cap video scratch space at startup.
    files = [p for p in cache.iterdir()
             if p.name.startswith(("upload-", "song-", "preview-", "cut-", "youtube-"))
             and p.is_file() and not p.is_symlink()]
    used = 0
    for file in sorted(files, key=lambda p: p.stat().st_mtime, reverse=True):
        stat = file.stat()
        used += stat.st_size
        if used > 3 * 1024 ** 3 or time.time() - stat.st_mtime > 7 * 86400:
            file.unlink(missing_ok=True)


class Manager:
    def __init__(self, game, cache, readonly, *, after_update=False):
        if not any((game / root).is_dir() and not (game / root).is_symlink() for root in ROOTS):
            raise ValueError("Choose the game folder containing Songs or Songs 2.")
        cache = cache.expanduser().resolve()
        if any(cache.is_relative_to(game.resolve() / root) for root in (*ROOTS, "Save")):
            raise ValueError("Keep the cache outside song folders and Save.")
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        prune(cache)
        self.catalog = Catalog(game, cache)
        self.media = Media(cache)
        self.readonly = readonly
        self.footing_file = cache / "footing.json"
        self.clips = {}
        self.scan_lock = threading.Lock()
        # Applying an update waits for the previous worker's scan to finish.
        # Only a complete, compatible snapshot (including an empty one) has a revision.
        if not after_update or not self.catalog.revision or self.catalog.cache_error:
            self.start_scan()

    def start_scan(self):
        if self.scan_lock.acquire(blocking=False):
            self.catalog.info["scanning"] = True

            def scan():
                try:
                    self.catalog.scan()
                finally:
                    self.scan_lock.release()
            threading.Thread(target=scan, daemon=True).start()

    def list_songs(self, status_only=False):
        with self.catalog.lock:
            info = dict(self.catalog.info, revision=self.catalog.revision, readonly=self.readonly)
            items = self.catalog.items
        if info["scanning"]:
            info["errors"] = []
        if not status_only and (info["revision"] or not info["scanning"]):
            info["songs"] = list(items.values())
            try:
                info["footing"] = validate_footing(json.loads(self.footing_file.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                info["footing"] = DEFAULT_FOOTING
        return info

    def song(self, key):
        song = self.catalog.items.get(key)
        if not song:
            raise ValueError("Song no longer available. Rescan the library.")
        return song

    def thumbnail(self, key, number):
        song = self.song(key)
        name = song["thumb"] if number == "cover" else song["movies"][int(number)]
        return self.media.thumbnail(local_file(self.catalog.folder(song), name))

    def upload(self, stream, length):
        if not 0 < length <= MAX_FILE:
            raise ValueError("Choose a local video up to 1 GiB.")
        with tempfile.TemporaryDirectory(dir=self.media.cache) as tmp:
            staged = Path(tmp) / "source"
            with staged.open("wb") as out:
                remaining = length
                while remaining:
                    chunk = stream.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError("Upload was interrupted.")
                    out.write(chunk)
                    remaining -= len(chunk)
            name = "upload-" + install.hash_file(staged) + ".video"
            file = self.media.cached(name, lambda dest: os.replace(staged, dest))
        return self.media.source(file, local=True)

    def command(self, action, data):
        if action == "rescan":
            self.start_scan()
            return {}
        if action == "footing":
            # The manager URL changes each launch. Store choices beside the
            # thumbnail cache, outside the game profiles and song folders.
            footing = validate_footing(data)
            with tempfile.TemporaryDirectory(dir=self.media.cache) as tmp:
                staged = Path(tmp) / "footing.json"
                staged.write_text(json.dumps(footing), encoding="utf-8")
                staged.replace(self.footing_file)
            return footing
        song = self.song(data["song"])
        # An editor opened from the previous snapshot may still be showing
        # different files at these movie or chart indices after a refresh.
        if (action in ("charts", "chart", "local", "detail", "render", "prepare-local")
                and "stamp" in data and data["stamp"] != song["stamp"]):
            raise ValueError("This song changed. Reopen it to use the latest files.")
        folder = self.catalog.folder(song)
        if action == "charts":
            return steps.choices(folder, song)
        if action == "edit-open":
            return chartedit.open_chart(self.catalog, song, data, self.media)
        if action == "chart":
            return steps.preview(folder, song, data["key"], self.media)
        if action == "detail":
            _, record = install.latest(self.catalog, song)
            result = dict(backup=record, audio=None, duration=None, movie_mtime_ms={}, playback=None)
            if not song["block"] and suffix(song["chart"]) in (".sm", ".ssc"):
                raw = read_chart(local_file(folder, song["chart"]))
                if digest(raw) != song["chart_hash"]:
                    raise ValueError("The chart changed. Rescan and reopen the song.")
                result["playback"] = playback(raw)
            for name in song["movies"]:
                try:
                    modified = local_file(folder, name).stat().st_mtime_ns // 1_000_000
                except (OSError, ValueError):
                    # A movie can disappear between the library scan and opening the editor.
                    modified = None
                result["movie_mtime_ms"][name] = modified
            if song["music"]:
                try:
                    result.update(self.media.music(local_file(folder, song["music"])))
                except (OSError, ValueError) as exc:
                    result["music_error"] = str(exc)
            return result
        if action == "search":
            return search(data["query"], song, data.get("offset", 0))
        if action == "quality":
            key = video_id(data["url"])
            try:
                return youtube_quality(key)
            except (OSError, ValueError):
                # An unavailable format must not prevent selection or a later retry.
                return {}
        if action == "youtube":
            return self.media.source(self.media.download(video_id(data["url"])))
        if action == "local":
            name = song["movies"][int(data["index"])]
            return self.media.source(local_file(folder, name), local=True)
        if action in ("render", "prepare-local"):
            key = data["key"]
            if action == "prepare-local":
                file = self.media.resolve(key)
                uploaded = file.parent == self.media.cache and re.fullmatch(r"upload-[0-9a-f]{64}\.video", file.name)
                installed = file.parent == folder and file.name in song["movies"]
                if not (uploaded or installed):
                    raise ValueError("Select a local video for this song first.")
                result = self.media.full_video(key)
                start, end, fade = 0, result["duration"], False
            else:
                start, end, fade = float(data["start"]), float(data["end"]), bool(data["fade"])
                result = self.media.render(key, start, end, fade)
            ref = secrets.token_hex(16)
            # Two songs may share identical cached video bytes. Keep the name
            # with this preparation, independent of the shared media key.
            details = dict(start=start, end=end, fade=fade, downloaded=data.get("downloaded") is True,
                           source=str(data.get("source", ""))[:250])
            download = mp4_filename(song, self.catalog.items.values()) if action == "render" else None
            clip = PreparedClip(song["id"], song["stamp"], result["clip"], details, download)
            self.clips[ref] = clip
            return {**result, "ref": ref, "download": clip.download}
        if action in ("install", "save-playback", "undo", "edit-save", "edit-undo"):
            if self.readonly:
                raise ValueError("Launched in read-only mode.")
            if data.get("confirm") is not True:
                raise ValueError("Review and confirm this change first.")
            with self.catalog.lock:
                song = self.song(data["song"])
                if data.get("stamp") != song["stamp"]:
                    raise ValueError("The song changed. Reopen it and review again.")
                if action in ("edit-save", "edit-undo"):
                    return chartedit.write(self.catalog, song, data, undo=action == "edit-undo")
                if action == "undo":
                    return install.undo(self.catalog, song)
                if action == "save-playback":
                    return install.install(self.catalog, song, None, {}, playback=data["playback"])
                clip = self.clips[data["ref"]]
                if (clip.song_id, clip.stamp) != (song["id"], song["stamp"]):
                    raise ValueError("The cut belongs to another version of the song.")
                return install.install(self.catalog, song, self.media.resolve(clip.key), clip.details,
                                       playback=data.get("playback"))
        raise ValueError("Unknown operation.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Keep session links and song names out of access logs.

    def end_headers(self):
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if getattr(self, "editor_page", False):
            # Pixi compiles its WebGL shaders at runtime. Restrict these permissions
            # to the local editor document, with no remote content or connections.
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; "
                             "script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                             "worker-src 'self' blob:; connect-src 'self' data: blob:; media-src 'self' data: blob:; "
                             "base-uri 'none'; frame-ancestors 'self'; form-action 'none'")
        else:
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' https://i.ytimg.com; "
                             "frame-src 'self' https://www.youtube-nocookie.com/embed/; "
                             "style-src 'self' 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        super().end_headers()

    def respond(self, value, code=200):
        self.send_body(json.dumps(value).encode(), "application/json", code)

    def send_body(self, body, kind, code=200):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, file, kind=None, attachment=None):
        with file.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            start, end = 0, size - 1
            requested = self.headers.get("Range")
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                if not match or not any(match.groups()):
                    return self.send_error(416)
                if match[1]:
                    start = int(match[1])
                    end = min(end, int(match[2] or end))
                else:
                    start = max(0, size - int(match[2]))
                if start > end:
                    return self.send_error(416)
            self.send_response(206 if requested else 200)
            if requested:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Content-Type", kind or mimetypes.guess_type(file.name)[0])
            if attachment:
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(attachment, safe=""))
            self.send_header("Cache-Control", "private, max-age=86400" if file.suffix == ".jpg" else "no-cache")
            self.end_headers()
            stream.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = stream.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def post(self, path):
        server, app = self.server, self.server.app
        length = int(self.headers.get("Content-Length", "0"))
        if self.headers.get("X-Video-Manager") != "1":
            return self.send_error(403)
        if self.headers.get("X-Manager-Version", server.version) != server.version:
            return self.respond({"error": "The manager was updated in another tab. Refresh this page."}, 409)
        if path == "upload":
            return self.respond(app.upload(self.rfile, length))
        limit = 40 * 1024**2 if path == "edit-save" else 32 * 1024
        if not 0 < length <= limit:
            return self.send_error(413)
        data = json.loads(self.rfile.read(length))
        if path in ("check-update", "apply-update"):
            updater = server.updater
            if updater is None:
                raise ValueError("Start the manager with the updater-enabled launcher.")
            if path == "check-update":
                return self.respond(updater.check())
            with server.gate:
                if app.readonly or not updater.pending or data.get("version") != updater.pending:
                    raise ValueError("No matching update is ready. Check for updates again.")
                if server.jobs != 1 or app.scan_lock.locked():
                    raise ValueError("Wait for the current task or library scan to finish, then refresh again.")
                updater.switch_to = updater.pending
            # Stop accepting requests before telling the browser to reload.
            # Its next connection queues on the launcher's listening socket.
            try:
                server.shutdown()
                return self.respond({"switching": updater.switch_to})
            finally:
                server.answered.set()
        return self.respond(app.command(path, data))

    def dispatch(self):
        app = self.server.app
        if (self.headers.get("Host") != self.server.address
                or not self.path.startswith(self.server.prefix)
                or self.headers.get("Origin", self.server.origin) != self.server.origin):
            return self.send_error(403)
        path = self.path[len(self.server.prefix):].split("?")[0]
        if self.command == "POST":
            with self.server.gate:
                if self.server.updater and self.server.updater.switch_to:
                    return self.respond({"error": "Switching versions. Refresh this page."}, 409)
                self.server.jobs += 1
            try:
                return self.post(path)
            finally:
                with self.server.gate:
                    self.server.jobs -= 1
        skin = re.fullmatch(r"noteskin/(dance|pump)(?:/([a-zA-Z0-9]+))?", path)
        if skin:
            if not skin[2]:
                return self.respond(noteskin.manifest(app.catalog.game, skin[1]))
            file = noteskin.texture(app.catalog.game, skin[1], skin[2])
            return self.send_file(file, "image/png") if file else self.send_error(404)
        if path == "smeditor/app/index.html" or re.fullmatch(
                r"smeditor/assets/(?:font/|svg/|icon/)?[\w. -]+\.(?:js|css|woff2|png|svg|wav|ico)", path):
            self.editor_page = path == "smeditor/app/index.html"
            file = WEB / path
            if file.suffix in (".js", ".css"):
                kind = "text/javascript" if file.suffix == ".js" else "text/css"
                return self.send_body(gzip.decompress(file.with_suffix(file.suffix + ".gz").read_bytes()), kind)
            return self.send_file(file)
        if path == "app.js":
            try:
                script = browser_script(EDITOR_SCRIPTS)
            except OSError:
                # A partial installation can still edit videos and explain
                # what to restore when the chart tab is opened.
                script = (WEB / "app.js").read_bytes()
            return self.send_body(script, "text/javascript; charset=utf-8")
        if path == "dance-worker.js":
            return self.send_body(browser_script(WORKER_SCRIPTS), "text/javascript; charset=utf-8")
        if path == "sync-worker.js":
            return self.send_file(WEB / path, "text/javascript")
        if path == "clap.ogg":
            return self.send_file(WEB / "clap.ogg", "audio/ogg")
        if path in ("", "app.css"):
            return self.send_file(WEB / (path or "index.html"))
        if path in ("library", "library-status"):
            result = app.list_songs(status_only=path == "library-status")
            result["release"] = {"current": self.server.version, "notice": self.server.notice,
                                 "ready": self.server.updater.pending if self.server.updater else None}
            return self.respond(result)
        thumb = re.fullmatch(r"thumb/([0-9a-f]{24})/(cover|\d+)", path)
        if thumb:
            return self.send_file(app.thumbnail(*thumb.groups()))
        export = re.fullmatch(r"export/([0-9a-f]{32})", path)
        if export:
            clip = app.clips.get(export[1])
            if not clip or not clip.download:
                return self.send_error(404)
            return self.send_file(app.media.resolve(clip.key), "video/mp4", attachment=clip.download)
        data = re.fullmatch(r"media/([0-9a-f]{64})", path)
        if data:
            file = app.media.resolve(data[1])
            kind = {".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav",
                    ".flac": "audio/flac"}.get(file.suffix.lower(), "video/mp4")
            return self.send_file(file, kind)
        self.send_error(404)

    def do_GET(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (KeyError, IndexError, TypeError, ValueError, OSError, OverflowError) as exc:
            self.respond({"error": str(exc) or "Missing data. Reopen the song."}, 400)
        except Exception as exc:
            self.respond({"error": f"Operation failed. {exc}"}, 500)

    do_POST = do_GET


def serve(app, port=0, *, listener=None, prefix=None, updater=None, notice=""):
    if listener is None:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    else:
        server = ThreadingHTTPServer(listener.getsockname(), Handler, bind_and_activate=False)
        server.socket.close()
        server.socket = listener
        server.server_port = listener.getsockname()[1]
    server.app = app
    server.version = updates.version_at(Path(__file__).resolve().parent)
    server.updater, server.notice = updater, notice
    server.gate, server.jobs = threading.Lock(), 0
    server.answered = threading.Event()
    server.address = "127.0.0.1:" + str(server.server_port)
    server.origin = "http://" + server.address
    server.prefix = prefix or "/" + secrets.token_urlsafe(24) + "/"
    return server


def worker():
    """One server process per release, controlled by launcher.py over private pipes."""
    import signal
    from launcher import is_update

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    config = json.loads(sys.stdin.readline())
    listener = socket.socket(fileno=config["fd"])
    app = Manager(Path(config["game"]), Path(config["cache"]), config["readonly"],
                  after_update=is_update(config))
    updater = updates.Updates(Path(config["root"]), config["version"], app.readonly)
    with serve(app, listener=listener, prefix=config["prefix"], updater=updater,
               notice=config["notice"]) as server:
        if server.version != config["version"]:
            raise ValueError("The server launched from the wrong manager folder.")
        print("ready", flush=True)
        if sys.stdin.readline() != "serve\n":
            return
        # Stop the worker if the launcher disappears with its console.
        def watch_launcher():
            if not os.read(sys.stdin.fileno(), 1):
                server.shutdown()
        threading.Thread(target=watch_launcher, daemon=True).start()
        server.serve_forever(poll_interval=0.1)
        if updater.switch_to:
            server.answered.wait(timeout=5)
            print(updater.switch_to, flush=True)


if __name__ == "__main__":
    from launcher import main
    main()

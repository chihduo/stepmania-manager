"""Scan both physical libraries and plan narrowly scoped background tag edits."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading

ROOTS = ("Songs", "Songs 2")
DUPLICATE = "Both roots contain this pack and song path."
CHARTS = (".ssc", ".sma", ".sm", ".dwi", ".bms", ".bme", ".bml", ".pms", ".ksf")
MOVIES = set(".avi .f4v .flv .mkv .mp4 .mpeg .mpg .mov .ogv .webm .wmv".split())
IMAGES = set(".png .jpg .jpeg .bmp .gif .webp".split())
MUSIC = set(".ogg .oga .mp3 .wav .flac .opus .m4a".split())
# Match at line starts so commented tags and '#' in filenames stay data.
TAG = re.compile(rb"(?mi)^[ \t]*#([a-z0-9_]+)[ \t]*:((?:[^;\\]|\\.)*);", re.S)
CONTROL = re.compile(rb"(?i)#(?:bgchanges\w*|animations|fgchanges)\s*:")
CACHE_VERSION = "index-3"


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else str(value).encode()).hexdigest()


def suffix(name):
    return os.path.splitext(name)[1].lower()


def decode(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError:
        return raw.decode("cp1252", "replace")


def local_file(folder, name):
    """Only resolve immediate children, including on a case-sensitive WSL mount."""
    if not name or "/" in name or "\\" in name or name in (".", "..") or ":" in name:
        raise ValueError("The file is outside this song folder.")
    file = folder / name
    if file.is_symlink() or not file.is_file() or file.resolve().parent != folder:
        raise ValueError("A media file is missing or linked. Rescan the library.")
    return file


def tags(raw):
    # Skip large step blocks while retaining per-chart metadata such as #MUSIC.
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = b"   " + raw[3:]
    return [m for m in TAG.finditer(raw) if m[1].upper() not in (b"NOTES", b"NOTES2")]


def read_chart(path):
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Chart larger than 16 MiB")
    return path.read_bytes()


def background(raw, entries):
    """Return one safe edit span, visible targets, and a protection reason."""
    changes = [m for m in entries if m[1].upper().startswith(b"BGCHANGES")
               or m[1].upper() in (b"ANIMATIONS", b"FGCHANGES")]
    main = [m for m in changes if m[1].upper() in (b"BGCHANGES", b"BGCHANGES1")]
    targets = []
    block = ""
    if (len(CONTROL.findall(raw)) != len(changes) or len(main) > 1
            or any(m not in main and m[2].strip() for m in changes)):
        block = "Additional, duplicate or unrecognized background layers."
    for m in changes:
        if m[1].upper() == b"FGCHANGES":
            continue
        for cue in m[2].split(b","):
            fields = cue.split(b"=")
            if len(fields) > 1 and fields[1].strip().lower() != b"-nosongbg-":
                targets.append(decode(fields[1].strip()))
    if not main:
        # Insert before the first step block, outside the SSC step sections.
        notes = re.search(rb"(?mi)^[ \t]*#(?:NOTEDATA|NOTES2?)\s*:", raw)
        if not notes:
            return None, targets, "No standard song header found."
        at = notes.start()
        newline = b"\r\n" if b"\r\n" in raw else b"\n"
        return (at, at, b"#BGCHANGES:0.000=%s=1.000=1=1=0;" + newline), targets, block
    tag = main[0]
    if not tag[2].strip():
        return (tag.start(2), tag.end(2), b"0.000=%s=1.000=1=1=0"), targets, block
    cues = [c.strip() for c in tag[2].split(b",") if c.strip()]
    actual = [c for c in cues if not re.fullmatch(rb"[\d.+-]+=-nosongbg-(?:=.*)?", c, re.I)]
    if not actual and len(cues) == 1 and not block:
        # A lone -nosongbg- marker is a loader directive, not an authored sequence.
        at = tag.start(2)
        return (at, at, b"0.000=%s=1.000=1=1=0,"), targets, block
    fields = actual[0].split(b"=") if len(actual) == 1 else []
    if (len(fields) < 2 or len(fields) > 11 or not fields[1].strip()
            or not re.fullmatch(rb"[-+]?(?:0+\.?0*|\.0+)", fields[0].strip())
            or (len(fields) > 2 and not re.fullmatch(rb"1(?:\.0*)?", fields[2].strip()))
            or any(v.strip() not in (b"0", b"1", b"") for v in fields[3:6])
            or (len(fields) > 6 and fields[6].lower() not in (b"", b"stretch", b"stretchnoloop", b"stretchrewind"))
            or any(fields[7:])
            or suffix(decode(fields[1].strip())) not in MOVIES | IMAGES
            or any(c in fields[1] for c in (b"/", b"\\", b":"))):
        return None, targets, "Timed sequence, custom effect or nonstandard cue."
    start = tag.start(2) + tag[2].index(actual[0]) + len(fields[0]) + 1
    return (start, start + len(fields[1]), b"%s"), targets, block


def patch(raw, filename):
    span, _, reason = background(raw, tags(raw))
    if reason:
        raise ValueError(reason)
    start, end, template = span
    revised = raw[:start] + template % filename.encode("ascii") + raw[end:]
    _, targets, reason = background(revised, tags(revised))
    if reason or targets != [filename]:
        raise ValueError("Could not verify the new background reference.")
    return revised


def listing(folder):
    items = []
    with os.scandir(folder) as files:
        for entry in files:
            if entry.is_file(follow_symlinks=False):
                stat = entry.stat(follow_symlinks=False)
                items.append((entry.name, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    items.sort(key=lambda item: item[0].casefold())
    return [item[0] for item in items], digest(items)


def describe(folder, names, stamp):
    charts = sorted((n for n in names if suffix(n) in CHARTS),
                    key=lambda n: CHARTS.index(suffix(n)))
    if not charts:
        return None
    fmt = suffix(charts[0])
    lower = {n.casefold(): n for n in names}
    sound = [n for n in names if suffix(n) in MUSIC]
    movies = [n for n in names if suffix(n) in MOVIES]
    pictures = [n for n in names if suffix(n) in IMAGES]
    raw = read_chart(folder / charts[0])
    entries = tags(raw)
    fields = {}
    for match in entries:
        key = match[1].decode().upper()
        if key == "NOTEDATA":
            break
        fields.setdefault(key, decode(match[2].strip()))

    def named(key):
        return lower.get(fields.get(key, "").casefold())

    _, targets, block = background(raw, entries)
    if fmt not in (".ssc", ".sm"):
        block = f"{fmt} songs can be browsed and exported only."
    elif sum(suffix(n) == fmt for n in charts) != 1 or len(names) != len(lower):
        block = "Several files have the same priority."
    elif len([m for m in entries if m[1].upper() == b"MUSIC" and m[2].strip()]) > 1:
        block = "Several music entries share this background."
    music = named("MUSIC") or (sound[0] if len(sound) == 1 else None)
    if music not in sound:
        music = None
        block = block or "No unambiguous song audio."
    banner = named("BANNER")
    still = named("BACKGROUND")
    if still not in pictures:
        still = next((n for n in pictures if "bg" in n.lower() or "background" in n.lower()),
                     banner if banner in pictures else next(iter(pictures), None))
    linked = [lower[t.casefold()] for t in targets if lower.get(t.casefold()) in movies]
    video = next(iter(linked), None)
    declared = named("BACKGROUND")
    if not targets and declared in movies:
        video = declared
    note = "Selected by the active chart."
    if not video and not targets and len(movies) == 1:
        video = movies[0]
        note = "Only movie in the folder. StepMania may select it automatically."
    if video and (banner == video or "banner" in video.lower()):
        note = "This movie may be a banner. Adding a separate background keeps the banner."
        kind = "Check banner"
    elif video:
        kind = ("Script" if video.lower() in ("mv-bg.mp4", "mv-bg.avi") else
                "Managed" if video.startswith("vm-") else "Pack video")
    elif any(suffix(t) in MOVIES for t in targets):
        kind, note = "Broken link", "Movie not found locally. Check for a shared file."
    elif movies:
        kind, note = "Unlinked", "Local movies found without a clear active reference."
    else:
        kind, note = "No video", "Showing artwork when available."
    rel = "/".join(folder.parts[-3:])
    if video and video == named("PREVIEWVID") and not targets:
        note = "The only movie is listed as a preview. Check the gameplay background."
        kind = "Check preview"
    return dict(id=digest(rel)[:24], path=rel, root=folder.parts[-3], pack=folder.parts[-2],
                title=fields.get("TITLE") or fields.get("TITLETRANSLIT") or folder.name,
                artist=fields.get("ARTIST") or fields.get("ARTISTTRANSLIT") or "",
                subtitle=fields.get("SUBTITLE", ""), chart=charts[0], charts=charts,
                music=music, video=video, movies=movies, targets=targets, kind=kind,
                thumb=video or next((n for n in movies if n != banner), None) or still,
                note=note, block=block, stamp=stamp, chart_hash=digest(raw),
                offset=fields.get("OFFSET", "0"))


def subdirs(parent):
    with os.scandir(parent) as files:
        return sorted((Path(f.path) for f in files
                       if not f.name.startswith(".") and f.is_dir(follow_symlinks=False)),
                      key=lambda p: p.name.casefold())


class Catalog:
    def __init__(self, game, cache):
        self.game = game.resolve()
        self.db = cache / "library.sqlite"
        self.items = {}
        self.lock = threading.Lock()
        self.info = dict(scanning=False, count=0, errors=[])
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE IF NOT EXISTS songs (path TEXT PRIMARY KEY, stamp TEXT, data TEXT)")

    def folder(self, song):
        folder = self.game / song["path"]
        if folder.resolve() != folder or not folder.is_dir():
            raise ValueError("Song folder moved or linked. Rescan the library.")
        return folder

    def fresh(self, song):
        folder = self.folder(song)
        names, stamp = listing(folder)
        now = describe(folder, names, stamp)
        if not now or now["stamp"] != song["stamp"] or now["chart_hash"] != song["chart_hash"]:
            raise ValueError("The song changed. Rescan and review it again.")
        if now["block"] or song["block"]:
            raise ValueError(now["block"] or song["block"])
        return folder

    def update(self, folder):
        song = describe(folder, *listing(folder))
        previous = self.items.get(song["id"], {})
        song["history"] = previous.get("history")
        if previous.get("block") == DUPLICATE:
            song["block"] = previous["block"]
        self.items = {**self.items, song["id"]: song}
        return song

    def scan(self):
        with self.lock:
            self.info = dict(scanning=True, count=0, errors=[])
            try:
                with sqlite3.connect(self.db) as db:
                    self._scan(db)
            except Exception as error:
                self.info["errors"].append(str(error))
            finally:
                self.info["scanning"] = False

    def _scan(self, db):
        result, seen = {}, {}
        for root in ROOTS:
            parent = self.game / root
            if not parent.is_dir() or parent.is_symlink():
                continue
            for pack in subdirs(parent):
                log = pack / "mv-backgrounds.log"
                history = {}
                if log.is_file() and not log.is_symlink() and log.stat().st_size < 5_000_000:
                    for line in log.read_text(errors="replace").splitlines():
                        parts = line.split(" | ", 2)
                        if len(parts) == 3:
                            history[parts[0]] = parts[2]
                for folder in subdirs(pack):
                    try:
                        names, stamp = listing(folder)
                        key = (str(folder), CACHE_VERSION + stamp)
                        cached = db.execute("SELECT data FROM songs WHERE path=? AND stamp=?", key).fetchone()
                        song = json.loads(cached[0]) if cached else describe(folder, names, stamp)
                        if not song:
                            continue
                        if not cached:
                            db.execute("INSERT OR REPLACE INTO songs VALUES(?,?,?)",
                                       (*key, json.dumps(song)))
                        song["history"] = history.get(folder.name)
                        relative = (pack.name, folder.name)
                        other = seen.setdefault(str(relative).casefold(), song)
                        if other is not song:
                            other["block"] = song["block"] = DUPLICATE
                        result[song["id"]] = song
                        self.info["count"] = len(result)
                    except (ValueError, OSError) as error:
                        self.info["errors"].append(f"{folder.name} — {error}")
        self.items = result

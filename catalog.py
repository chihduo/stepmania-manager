"""Scan both physical libraries and plan narrowly scoped background tag edits."""
from contextlib import closing, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import NamedTuple

ROOTS = ("Songs", "Songs 2")
DUPLICATE = "Both roots contain this pack and song path."
BACKGROUND_CHARTS = (".ssc", ".sma", ".sm")
CHARTS = BACKGROUND_CHARTS + (".dwi", ".bms", ".bme", ".bml", ".pms", ".ksf")
MOVIES = set(".avi .f4v .flv .mkv .mp4 .mpeg .mpg .mov .ogv .webm .wmv".split())
IMAGES = set(".png .jpg .jpeg .bmp .gif .webp".split())
MUSIC = set(".ogg .oga .mp3 .wav .flac .opus .m4a".split())
# A header tag starts a line or follows the terminator of another tag.
TAG = re.compile(rb"(?mi)(?:^|(?<=;))[ \t]*#([a-z0-9_]+)[ \t]*:((?:[^;\\]|\\.)*);", re.S)
CONTROL = re.compile(rb"(?i)#(?:bgchanges\w*|animations|fgchanges)\s*:")
DWI_TAG = re.compile(rb"(?i)#([a-z0-9_]+)[ \t]*:([^;]*);")
# Stock single-file effects whose movie reference is always File1.
MOVIE_EFFECTS = {b"", b"stretch", b"stretchnormal", b"stretchnoloop", b"stretchrewind", b"centered",
                 b"upperleft", b"stretchnormalalignleft", b"stretchnormalblue",
                 b"stretchnormalgreen", b"stretchnormalred"}
# The stock transitions affect how the old background exits, not the new movie's timing.
TRANSITIONS = {b"", b"crossfade", b"crossfade_faster", b"crossfade_fastest",
               b"fadecenterhorizontal", b"fadecentervertical", b"fadedown", b"fadeup",
               b"fadeleft", b"faderight", b"slidedown", b"slideup", b"slideleft", b"slideright"}
ROWS_PER_BEAT = 48
CACHE_VERSION = "index-5"
# Only re-evaluate refused songs when installation rules broaden. Do not use
# user-facing error text as a cache key or invalidate every compatible chart.
INSTALL_RULES = 1


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else str(value).encode()).hexdigest()


def suffix(name):
    return os.path.splitext(name)[1].lower()


def decode(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError:
        return raw.decode("cp1252", "replace")


def child_path(folder, name):
    """Only resolve immediate children, including on a case-sensitive WSL mount."""
    if not isinstance(name, str) or not name or name in (".", "..") or any(c in name for c in "/\\:"):
        raise ValueError("The file is outside this song folder.")
    return folder / name


def local_file(folder, name):
    file = child_path(folder, name)
    if file.is_symlink() or not file.is_file() or file.resolve().parent != folder:
        raise ValueError("A media file is missing or linked. Rescan the library.")
    return file


def tags(raw):
    # Skip large step blocks while retaining per-chart metadata such as #MUSIC.
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = b"   " + raw[3:]
    entries = []
    last = 0
    for m in TAG.finditer(raw):
        # Inline SMA tags are common. Do not treat a stray semicolon in
        # a comment as the end of a real tag.
        if m.start() != last and raw[m.start() - 1:m.start()] == b";":
            continue
        last = m.end()
        if m[1].upper() not in (b"NOTES", b"NOTES2"):
            entries.append(m)
    return entries


def read_chart(path):
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Chart larger than 16 MiB")
    return path.read_bytes()


class BackgroundEdit(NamedTuple):
    start: int
    end: int
    template: bytes
    beat: float = 0.0
    target: int = 0
    fields: tuple = ()
    previous: float | None = None
    following: float | None = None
    # For repeated uses of one movie, (target index, byte start, byte end)
    # in file order. The main fields above describe the first cue in time.
    occurrences: tuple = ()

    @property
    def effect(self):
        return self.fields[6].lower() if len(self.fields) > 6 else b""

    @property
    def loop(self):
        # StepMania gives a named effect precedence over the legacy loop bit.
        if not self.fields:
            return False  # The installation template plays once.
        if self.effect:
            return self.effect != b"stretchnoloop"
        return len(self.fields) < 6 or self.fields[5].strip() == b"1"


def _cue_boundaries(value, movie_names):
    """Like the game, consider a complete local filename before splitting on commas."""
    masked = value
    for name in movie_names:
        if "," not in name or any(c in name for c in "=;/\\:\r\n"):
            continue
        # Never join two possible media references or guess a missing file.
        if any(suffix(name[:i]) in MOVIES | IMAGES for i, c in enumerate(name) if c == ","):
            continue
        pattern = rb"(?<==)" + re.escape(name.encode("utf-8")) + rb"(?=[=,]|\s*$)"
        masked = re.sub(pattern, lambda m: m[0].replace(b",", b"_"), masked, flags=re.I)
    return masked


def _cues(tag, movie_names):
    """Keep byte offsets so a replacement cannot match a comment or another cue."""
    # Mask line comments before splitting. Their commas and equals signs are not fields.
    value = re.sub(rb"//[^\r\n]*", lambda m: b" " * len(m[0]), tag[2])
    boundaries = _cue_boundaries(value, movie_names)
    for match in re.finditer(rb"[^,]+", boundaries):
        cue = value[match.start():match.end()].strip()
        if not cue:
            continue
        fields = cue.split(b"=")
        if (len(fields) > 1 and fields[1].strip().lower() == b"-nosongbg-"
                and re.fullmatch(rb"[\d.+-]+", _cue_position(fields[0]))):
            continue
        start = tag.start(2) + match.start() + len(match[0]) - len(match[0].lstrip())
        yield start + len(fields[0]) + 1, fields


def _cue_position(value):
    # SMALoader delegates backgrounds to SMLoader, which reads the numeric
    # prefix as beats, even on values such as 0r. Preserve the original bytes.
    return value.strip().lower().removesuffix(b"r")


def _cue_error(fields):
    if (not 2 <= len(fields) <= 11 or not fields[1].strip()
            or not re.fullmatch(rb"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", _cue_position(fields[0]))):
        return "Unrecognized background cue."
    ext = suffix(decode(fields[1].strip()))
    if ext not in MOVIES | IMAGES or any(c in fields[1] for c in (b"/", b"\\", b":", b"\r", b"\n")):
        return "The background must be a movie or image in this song folder."
    if len(fields) > 2 and not re.fullmatch(rb"1(?:\.0*)?", fields[2].strip()):
        return "Studio can only replace a background that plays at 1× speed."
    # The optional extended fields are effect, second file, transition and two colors.
    effect, second, transition, *colors = (fields[6:] + [b""] * 5)[:5]
    if any(v.strip() not in (b"0", b"1", b"") for v in fields[3:6]):
        return "The background has unrecognized playback flags."
    if second:
        return "This background uses a second file. Studio can only replace a single-file background."
    if effect.lower() not in MOVIE_EFFECTS:
        return f"Studio does not support the background effect “{decode(effect[:64])}”."
    if transition.lower() not in TRANSITIONS:
        return f"Studio does not support the background transition “{decode(transition[:64])}”."
    if any(colors):
        return "This background uses custom colors."
    return ""


def background(raw, entries, movie_names=()):
    """Identify one replaceable movie, every reference to it, and any reason to stop."""
    changes = [m for m in entries if m[1].upper().startswith(b"BGCHANGES")
               or m[1].upper() in (b"ANIMATIONS", b"FGCHANGES")]
    # SM, SSC and SMA all treat ANIMATIONS as a layer-one alias.
    main = [m for m in changes if m[1].upper() in (b"BGCHANGES", b"BGCHANGES1")
            or (m[1].upper() == b"ANIMATIONS" and m[2].strip())]
    targets = []
    block = ""
    if (len(CONTROL.findall(raw)) != len(changes) or len(main) > 1
            or any(m not in main and m[2].strip() for m in changes)):
        block = "Studio cannot isolate the movie in overlapping, extra or unrecognized background layers."
    cues = []
    for m in changes:
        if m[1].upper() == b"FGCHANGES":
            continue
        parsed = list(_cues(m, movie_names))
        targets.extend(decode(fields[1].strip()) for _, fields in parsed if len(fields) > 1)
        if m in main:
            cues = parsed
    if block:
        return None, targets, block
    if not main:
        # Insert before the first step block, outside the SSC step sections.
        notes = re.search(rb"(?mi)^[ \t]*#(?:NOTEDATA|NOTES2?)\s*:", raw)
        if not notes:
            # Inline NOTES must immediately follow an actual parsed header.
            notes = next((m for tag in entries if (m := TAG.match(raw, tag.end()))
                          and m[1].upper() in (b"NOTES", b"NOTES2", b"NOTEDATA")), None)
        grid = next((m for m in entries if m[1].upper() == b"ROWSPERBEAT"), None)
        if not notes:
            return None, targets, "No standard song header found."
        # Keep a new SMA background before the per-difficulty timing blocks.
        at = min(notes.start(), grid.start()) if grid else notes.start()
        newline = b"\r\n" if b"\r\n" in raw else b"\n"
        return BackgroundEdit(at, at, b"#BGCHANGES:0.000=%s=1.000=1=1=0;" + newline), targets, block
    tag = main[0]
    if not tag[2].strip():
        return BackgroundEdit(tag.start(2), tag.end(2), b"0.000=%s=1.000=1=1=0"), targets, block
    if not cues and re.fullmatch(rb"\s*[\d.+-]+=-nosongbg-(?:=[^,]*)?,?\s*", tag[2], re.I):
        # A lone -nosongbg- marker is a loader directive, not an authored sequence.
        at = tag.start(2)
        return BackgroundEdit(at, at, b"0.000=%s=1.000=1=1=0,"), targets, block
    if not cues:
        return None, targets, "Unrecognized background cue."
    for _, fields in cues:
        error = _cue_error(fields)
        if error:
            return None, targets, error
    index = 0
    occurrences = ()
    previous = following = None
    if len(cues) > 1:
        movies = [i for i, name in enumerate(targets) if suffix(name) in MOVIES]
        if not movies:
            return None, targets, "This image sequence has no movie cue to replace."
        if len({targets[i].casefold() for i in movies}) > 1:
            return None, targets, "Different movies share this sequence. Studio cannot choose which one to replace."
        beats = [float(_cue_position(fields[0])) for _, fields in cues]
        if (any(not -10000 < beat < 1e8 for beat in beats)
                or len({round(beat * ROWS_PER_BEAT) for beat in beats}) != len(beats)):
            return None, targets, "The background changes have overlapping or invalid beats."
        index = min(movies, key=beats.__getitem__)
        if len(movies) > 1:
            # A single substitution must cover all activations, including
            # those separated by stills. Preserve the per-cue playback flags.
            occurrences = tuple((i, cues[i][0], cues[i][0] + len(cues[i][1][1])) for i in movies)
        previous = max((b for b in beats if b < beats[index]), default=None)
        following = min((b for b in beats if b > beats[index]), default=None)
    start, fields = cues[index]
    beat = float(_cue_position(fields[0]))
    # StepMania reserves -10000 for its initial fallback.
    if not -10000 < beat < 1e8:
        return None, targets, "The background start beat is outside the supported range."
    return BackgroundEdit(start, start + len(fields[1]), b"%s", beat, index, tuple(fields),
                          previous, following, occurrences), targets, block


def _movie_timing(fields):
    # Use the same timing events as Charts & dance, with the song's offset
    # applied once in the browser. SSC per-difficulty timing is unrelated.
    from steps import timeline
    timing = {name: re.sub(r"//[^\r\n]*", "", fields[name])
              for name in ("BPMS", "STOPS", "FREEZES", "DELAYS", "WARPS") if name in fields}
    try:
        if "ROWSPERBEAT" in fields:
            from legacy import sma_value
            resolution = int(fields["ROWSPERBEAT"].split(",")[0].split("=")[-1])
            if not 1 <= resolution <= 1000000:
                return None
            timing = {name: sma_value(name, value, resolution) for name, value in timing.items()}
        return timeline(timing)
    except ValueError:
        return None


def playback(raw, movie_names=()):
    entries = tags(raw)
    span, _, reason = background(raw, entries, movie_names)
    if reason:
        raise ValueError(reason)
    return dict(beat=span.beat, loop=span.loop, effect=span.effect.decode("ascii"),
                previous=span.previous, following=span.following, occurrences=len(span.occurrences) or 1,
                timing=_movie_timing(song_fields(entries)))


def movie_lead(beat, fields):
    """Seconds from the first frame to beat zero, using StepMania note rows."""
    if not beat:
        return 0.0
    if beat > 0:
        points = _movie_timing(fields)
        if not points:
            return None
        row_beat = round(beat * ROWS_PER_BEAT) / ROWS_PER_BEAT
        point = next(p for p in reversed(points) if p["beat"] <= row_beat)
        if row_beat == point["beat"]:
            return -point["hit"]
        return -(point["after"] + (row_beat - point["beat"]) * point["slope"])
    bpms = fields.get("BPMS", "")
    first = re.sub(r"//[^\r\n]*", "", bpms).strip().split(",", 1)[0]
    position, _, value = first.partition("=")
    try:
        bpm = float(value)
        if float(position) == 0 and 0.001 <= bpm <= 1e8:
            return -round(beat * ROWS_PER_BEAT) / ROWS_PER_BEAT * 60 / bpm
    except ValueError:
        pass
    return None


def _edit_playback(raw, span, options):
    """Change only start and loop fields, preserving other fields and comments."""
    if not isinstance(options, dict) or options.keys() - {"beat", "loop"}:
        raise ValueError("Invalid background playback options.")
    fields = span.fields
    beat = options.get("beat", span.beat)
    loop = options.get("loop", span.loop)
    if type(beat) not in (int, float) or not -10000 < beat < 1e8 or type(loop) is not bool:
        raise ValueError("Choose a valid background beat and loop setting.")
    changes = []

    def replace(index, value):
        left = span.start - len(fields[0]) - 1 + sum(len(f) + 1 for f in fields[:index])
        field = fields[index]
        start = left + len(field) - len(field.lstrip())
        changes.append((start, max(start, left + len(field.rstrip())), value))

    if beat != span.beat:
        beat = round(beat, 3)
        row = round(beat * ROWS_PER_BEAT)
        if ((span.previous is not None and row <= round(span.previous * ROWS_PER_BEAT))
                or (span.following is not None and row >= round(span.following * ROWS_PER_BEAT))):
            raise ValueError("The movie start cannot cross or overlap a timed image.")
        replace(0, f"{beat:.3f}".encode())
    if loop != span.loop:
        flag = b"1" if loop else b"0"
        if len(fields) < 6:
            defaults = [b"1.000", b"0", b"0", flag]
            end = span.end + sum(1 + len(f) for f in fields[2:])
            changes.append((end, end, b"=" + b"=".join(defaults[len(fields)-2:])))
        else:
            replace(5, flag)
        if span.effect:
            effect = b"StretchRewind" if fields[4].strip() == b"1" else b"StretchNormal"
            replace(6, effect if loop else b"StretchNoLoop")
    for start, end, value in reversed(changes):
        raw = raw[:start] + value + raw[end:]
    return raw, beat, loop


def patch(raw, filename, playback=None, *, keep_movie=False, movie_names=()):
    span, expected, reason = background(raw, tags(raw), movie_names)
    if reason:
        raise ValueError(reason)
    if span.occurrences and (keep_movie or playback):
        raise ValueError("This movie plays at several beats. Its individual playback settings must stay in place.")
    if keep_movie and expected:
        if expected[span.target].casefold() != filename.casefold():
            raise ValueError("The active movie changed. Reopen the song.")
        revised = raw
    else:
        if (any(c in filename for c in ";=\\/:#\n\r")
                or ("," in filename and not (keep_movie and filename in movie_names))):
            raise ValueError("This movie name cannot be written safely in a chart.")
        encoded = filename.encode("utf-8")
        if not filename.isascii():
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError:
                encoded = filename.encode("cp1252")
        chunks = []
        cursor = 0
        for index, start, end in span.occurrences or ((span.target, span.start, span.end),):
            chunks.extend((raw[cursor:start], span.template % encoded))
            expected[index:index + 1] = [filename]
            cursor = end
        chunks.append(raw[cursor:])
        revised = b"".join(chunks)
    updated, targets, reason = background(revised, tags(revised), movie_names)
    if reason or targets != expected:
        raise ValueError("Could not verify the new background reference.")
    if playback is not None:
        revised, beat, loop = _edit_playback(revised, updated, playback)
        checked, targets, reason = background(revised, tags(revised), movie_names)
        if reason or targets != expected or checked.beat != beat or checked.loop != loop:
            raise ValueError("Could not verify the new background settings.")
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


def song_fields(entries):
    fields = {}
    for match in entries:
        key = match[1].decode().upper()
        if key == "NOTEDATA" or (key == "ROWSPERBEAT" and key in fields):
            break
        fields.setdefault(key, decode(match[2].strip()))
    return fields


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
    dwi = fmt == ".dwi"
    # DWI allows several tags on one line and treats // as a line comment.
    if dwi:
        data = re.sub(rb"//[^\r\n]*", b"", raw)
        entries = list(DWI_TAG.finditer(data))
    else:
        entries = tags(raw)
    fields = song_fields(entries)
    if fmt == ".sma" and "PREVIEW" in fields:
        fields["PREVIEWVID"] = fields["PREVIEW"]

    def named(key):
        return lower.get(fields.get(key, "").casefold())

    offset = fields.get("OFFSET", "0")
    movie_beat = 0.0
    if dwi:
        # DWILoader reads #FILE and negates #GAP (milliseconds). Song::TidyUpData
        # uses the sole movie at beat zero. DWI has no SM background tag to edit.
        targets, block = [], ""
        if "FILE" in fields:
            fields["FILE"] = re.sub(r"^(?:\.[\\/])+", "", fields["FILE"])
        gap = fields.get("GAP", "0")
        offset = str(-int(gap) / 1000) if re.fullmatch(r"[+-]?[0-9]{1,10}", gap) else "0"
        if len(movies) > 1:
            block = "StepMania needs a single movie for DWI. This folder contains several movies."
        elif CONTROL.search(data):
            block = "This DWI file contains nonstandard background instructions."
        elif movies and (any(word in movies[0].lower() for word in ("banner", "preview"))
                         or movies[0] in (named("BANNER"), named("PREVIEWVID"), named("CDTITLE"))):
            block = "The only DWI movie may be a banner or preview. Studio will leave it in place."
    else:
        edit, targets, block = background(raw, entries, movies)
        if edit and not block:
            movie_beat = edit.beat
    music_tag = "FILE" if dwi else "MUSIC"
    music_key = music_tag.encode()
    if not dwi and fmt not in BACKGROUND_CHARTS:
        block = f"Studio cannot install a background for {fmt} songs."
    elif sum(suffix(n) == fmt for n in charts) != 1 or len(names) != len(lower):
        block = "Several files have the same priority."
    elif len({decode(m[2].strip()).casefold() for m in entries
              if m[1].upper() == music_key and m[2].strip()}) > 1:
        block = "Several music files share this background."
    music = named(music_tag)
    # StepMania falls back to local music when a pack renamed its audio.
    shared = dwi and any(c in fields.get("FILE", "") for c in "/\\:")
    if not music and len(sound) == 1 and not shared:
        music = sound[0]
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
    if not dwi and not targets and declared in movies:
        video = declared
    note = "Selected by the active chart."
    if not video and not targets and len(movies) == 1:
        video = movies[0]
        note = ("StepMania plays the single DWI movie from beat zero." if dwi else
                "Only movie in the folder. StepMania may select it automatically.")
    if video and (banner == video or "banner" in video.lower()):
        note = "This movie may be a banner."
        if not dwi:
            note += " Adding a separate background keeps the banner."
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
                offset=offset, movie_beat=movie_beat, movie_lead=movie_lead(movie_beat, fields))


def subdirs(parent):
    with os.scandir(parent) as files:
        return sorted((Path(f.path) for f in files
                       if not f.name.startswith(".") and f.is_dir(follow_symlinks=False)),
                      key=lambda p: p.name.casefold())


def _record(folder, stamp, data):
    """A cached record must still describe the physical song that was indexed."""
    try:
        song = json.loads(data)
        if not isinstance(song, dict):
            return None
        rules = song.pop("_install_rules", None)
        if song["block"] and rules != INSTALL_RULES:
            return None
        rel = "/".join(folder.parts[-3:])
        if (song["path"] == rel and song["id"] == digest(rel)[:24]
                and song["root"] in ROOTS and song["root"] == folder.parts[-3]
                and song["pack"] == folder.parts[-2] and stamp == CACHE_VERSION + song["stamp"]
                and all(isinstance(song[k], list) and all(isinstance(v, str) for v in song[k])
                        for k in ("charts", "movies", "targets"))
                and song["chart"] in song["charts"]
                and all(isinstance(song[k], str) for k in
                        ("title", "artist", "subtitle", "chart_hash", "kind", "note", "block", "offset"))
                and all(song[k] is None or isinstance(song[k], str) for k in ("music", "video", "thumb"))):
            return song
    except (TypeError, KeyError, ValueError):
        pass
    return None


def _duplicates(songs):
    # A duplicate is a property of the current library, never of a cached chart.
    seen = {}
    for song in songs.values():
        key = song["path"].split("/", 1)[1].casefold()
        other = seen.setdefault(key, song)
        if other is not song:
            other["block"] = song["block"] = DUPLICATE


STORE_SONG = "INSERT OR REPLACE INTO songs(path, stamp, data) VALUES(?,?,?)"


def _row(folder, song):
    stored = dict(song, _install_rules=INSTALL_RULES) if song["block"] else song
    return str(folder), CACHE_VERSION + song["stamp"], json.dumps(stored)


class Catalog:
    def __init__(self, game, cache):
        self.game = game.resolve()
        self.db = cache / "library.sqlite"
        self.items = {}
        self.lock = threading.Lock()
        self.info = dict(scanning=False, count=0, errors=[])
        self.revision = 0  # Zero means we have no complete list to show yet.
        self.cache_error = None
        self.retry_snapshot = False
        try:
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS songs (path TEXT PRIMARY KEY, stamp TEXT, data TEXT)")
                # The old songs table can include deleted folders and other games.
                # Publish membership and the matching song rows in one transaction.
                db.execute("CREATE TABLE IF NOT EXISTS snapshots (game TEXT PRIMARY KEY, version TEXT, total INTEGER)")
                db.execute("CREATE TABLE IF NOT EXISTS members (game TEXT, path TEXT, history TEXT, PRIMARY KEY(game,path))")
                self._restore(db)
        except sqlite3.Error as error:
            # The index is optional. Even a damaged database must allow a live scan.
            self.cache_error = (f"Library cache unavailable. {error}. "
                                "If this persists, stop the manager and move library.sqlite out of the cache folder.")

    def _restore(self, db):
        game = str(self.game)
        if not db.in_transaction:
            db.execute("BEGIN")
        header = db.execute("SELECT total FROM snapshots WHERE game=? AND version=?",
                            (game, CACHE_VERSION)).fetchone()
        if not header:
            return
        restored = {}
        for path, history, stamp, data in db.execute(
                "SELECT m.path, m.history, s.stamp, s.data FROM members m "
                "LEFT JOIN songs s ON s.path=m.path WHERE m.game=? ORDER BY m.rowid", (game,)):
            if not isinstance(path, str) or (history is not None and not isinstance(history, str)):
                return
            folder = Path(path)
            # Validate paths lexically. Resolving every directory here would undo
            # the benefit of a local snapshot, particularly for a Windows drive.
            if folder.parent.parent.parent != self.game or ".." in folder.parts:
                return
            song = _record(folder, stamp, data)
            if not song:
                return
            song["history"] = history
            restored[song["id"]] = song
        if len(restored) == header[0]:
            _duplicates(restored)
            self.items = restored
            self.info["count"] = len(restored)
            self.revision = 1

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
        # A duplicate may have appeared since the saved list was made.
        for root in ROOTS:
            parent = self.game / root
            if root != song["root"] and parent.is_dir() and not parent.is_symlink():
                for pack in subdirs(parent):
                    if (pack.name.casefold() == folder.parent.name.casefold()
                            and any(p.name.casefold() == folder.name.casefold() for p in subdirs(pack))):
                        raise ValueError(DUPLICATE)
        return folder

    def update(self, folder):
        # Called under the manager's write lock after a save, install or undo.
        song = describe(folder, *listing(folder))
        previous = self.items.get(song["id"], {})
        if not self.cache_error:
            try:
                with closing(sqlite3.connect(self.db)) as db, db:
                    db.execute(STORE_SONG, _row(folder, song))
            except sqlite3.Error as error:
                # The actual file operation already succeeded.
                self.info["errors"].append(f"Could not cache the updated song. {error}")
        song["history"] = previous.get("history")
        if previous.get("block") == DUPLICATE:
            song["block"] = DUPLICATE
        self.items = {**self.items, song["id"]: song}
        self.revision += 1
        return song

    def scan(self):
        with self.lock:
            baseline = self.items
            self.info = dict(scanning=True, count=0, errors=[])
        try:
            connection = nullcontext(None) if self.cache_error else closing(sqlite3.connect(self.db))
            with connection as db:
                # No write transaction or catalog lock during the filesystem walk.
                result, pending = self._scan(db)
                with self.lock:
                    self._finish_scan(db, baseline, result, pending)
        except Exception as error:
            self.info["errors"].append(f"Library scan failed. {error}")
        finally:
            with self.lock:
                if self.cache_error:
                    self.info["errors"].append(self.cache_error)
                self.info.update(scanning=False, count=len(self.items))

    def _finish_scan(self, db, baseline, result, pending):
        # A save after a folder was visited replaces its dictionary in items.
        # Recheck just those folders and discard any older queued rows.
        if baseline is not self.items:
            for key, current in self.items.items():
                if baseline.get(key) is current:
                    continue
                folder = self.folder(current)
                song = describe(folder, *listing(folder))
                if not song:
                    raise ValueError("A saved song disappeared. Rescan the library.")
                pending[key] = _row(folder, song)
                song["history"] = result.get(key, current)["history"]
                result[key] = song
        _duplicates(result)
        changed = not self.revision or result != self.items
        if db is not None and (changed or pending or self.retry_snapshot):
            try:
                with db:
                    db.executemany(STORE_SONG, pending.values())
                    if changed or self.retry_snapshot:
                        self._publish(db, result)
                self.retry_snapshot = False
            except sqlite3.Error as error:
                # Keep the live list usable. The next walk must retry membership
                # even if no more songs have changed since the failed commit.
                self.retry_snapshot = True
                self.info["errors"].append(f"Could not save the library cache. {error}")
        if changed:
            self.items = result
            self.revision += 1

    def _publish(self, db, result):
        game = str(self.game)
        db.execute("DELETE FROM members WHERE game=?", (game,))
        db.executemany("INSERT INTO members(game,path,history) VALUES(?,?,?)",
                       ((game, str(self.game / s["path"]), s["history"]) for s in result.values()))
        db.execute("INSERT OR REPLACE INTO snapshots(game,version,total) VALUES(?,?,?)",
                   (game, CACHE_VERSION, len(result)))

    def _scan(self, db):
        result, pending = {}, {}
        parents = [self.game / root for root in ROOTS]
        parents = [p for p in parents if p.is_dir() and not p.is_symlink()]
        if not parents:
            raise OSError("Song folders unavailable. Check the game folder and rescan.")
        for parent in parents:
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
                        song = None
                        if db is not None:
                            row = db.execute("SELECT data FROM songs WHERE path=? AND stamp=?", key).fetchone()
                            if row:
                                song = _record(folder, key[1], row[0])
                        if not song:
                            song = describe(folder, names, stamp)
                            if not song:
                                continue
                            pending[song["id"]] = _row(folder, song)
                        song["history"] = history.get(folder.name)
                        result[song["id"]] = song
                        self.info["count"] = len(result)
                    except (ValueError, OSError) as error:
                        # A transient drive failure should not erase a previously
                        # indexed song from the last working snapshot.
                        if isinstance(error, OSError) and digest(folder.relative_to(self.game).as_posix())[:24] in self.items:
                            raise
                        self.info["errors"].append(f"{folder.name} — {error}")
        return result, pending

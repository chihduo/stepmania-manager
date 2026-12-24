"""Edit one difficulty and save a complete SSC with a reversible per-song journal."""
import re
import time
import uuid

import catalog
import install
import legacy
import steps

DIFFICULTIES = legacy.DIFFICULTIES
TIMING = ("OFFSET", "BPMS", "STOPS", "DELAYS", "WARPS", "FAKES", "TIMESIGNATURES",
          "TICKCOUNTS", "COMBOS", "SCROLLS", "SPEEDS")
TAG = re.compile(rb"#([a-zA-Z0-9_]+)\s*:((?:[^;\\]|\\.)*);", re.S)
NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?", re.ASCII)
STALE = "This song changed. Rescan the library and reopen the chart."


def validate_rows(text, width):
    """Compare actual arrows, independent of measure subdivisions and whitespace."""
    if not isinstance(text, str) or not re.fullmatch(r"[01234MLF,\r\n \t]+", text):
        raise ValueError("This note encoding cannot be edited safely. Use standard taps, holds, rolls, mines, lifts or fakes.")
    active = set()
    events = []
    for measure, group in enumerate(text.split(",")):
        rows = group.split()
        if not rows or len(rows) > 192:
            raise ValueError(f"Check the subdivisions in measure {measure + 1}.")
        for i, row in enumerate(rows):
            if len(row) != width:
                raise ValueError(f"Expected {width} panels in measure {measure + 1}.")
            for column, value in enumerate(row):
                if value == "0":
                    continue
                if (column in active) != (value == "3"):
                    raise ValueError(f"Check the hold heads and tails in measure {measure + 1}.")
                if value in "24":
                    active.add(column)
                elif value == "3":
                    active.remove(column)
                events.append((measure * 192 + round(i * 192 / len(rows)), column, value))
    if active:
        raise ValueError("There is an unfinished hold or roll.")
    return events


def timing_value(name, text):
    if name not in TIMING or not isinstance(text, str):
        raise ValueError("Unsupported timing track.")
    if name == "OFFSET":
        if not NUMBER.fullmatch(text):
            raise ValueError("Enter a numeric offset.")
        steps.number(text)
        return text
    size = {"TIMESIGNATURES": (3,), "SPEEDS": (4,), "COMBOS": (2, 3)}.get(name, (2,))
    items = []
    last = -1
    for entry in text.split(","):
        if not entry.strip():
            continue
        fields = [f.strip() for f in entry.split("=")]
        if len(fields) not in size or not all(NUMBER.fullmatch(f) for f in fields):
            raise ValueError(f"Check the {name} timing track.")
        beat, value, *more = map(steps.number, fields)
        if beat < 0 or beat <= last or (name == "BPMS" and value < .001):
            raise ValueError(f"Check the beats and values in {name}.")
        if name in ("STOPS", "DELAYS", "WARPS", "FAKES") and value < 0:
            raise ValueError(f"Negative {name} cannot be edited safely.")
        if name in ("TIMESIGNATURES", "TICKCOUNTS", "COMBOS") and any(
                not n.is_integer() or n < (1 if name == "TIMESIGNATURES" else 0) for n in (value, *more)):
            raise ValueError(f"Invalid counts in {name}.")
        if name == "SPEEDS" and (more[0] < 0 or more[1] not in (0, 1)):
            raise ValueError("Check the speed duration and unit.")
        items.append("=".join(fields))
        last = beat
    if name == "BPMS" and not items:
        raise ValueError("Keep at least one BPM.")
    return ",".join(items)


def read_fields(data, start, end):
    fields = {}
    for tag in TAG.finditer(data, start, end):
        name = tag[1].decode().upper()
        if name in fields and name in (*TIMING, "METER", "DIFFICULTY", "STEPSTYPE", "MUSIC", "NOTES"):
            raise ValueError(f"Multiple {name} entries make this chart ambiguous.")
        fields[name] = tag.span(2)
    return fields


def apply_spans(raw, edits):
    for start, end, body in sorted(edits, reverse=True):
        raw = raw[:start] + body + raw[end:]
    return raw


class Sheet:
    def __init__(self, raw, part, ssc):
        self.raw = raw
        self.newline = b"\r\n" if b"\r\n" in raw else b"\n"
        self.ssc = ssc
        # Blank comments without changing byte offsets, including in legacy encodings.
        data = re.sub(rb"//[^\r\n]*", lambda m: b" " * len(m[0]), raw)
        tags = list(TAG.finditer(data))
        notes = [t for t in tags if t[1].upper() in (b"NOTES", b"NOTES2")]
        starts = [t for t in tags if t[1].upper() == b"NOTEDATA"] if ssc else notes
        self.sections = list(steps.sections(raw))
        if (len(starts) != len(notes) or len(notes) != len(self.sections)
                or not 0 <= part < len(starts) or notes[part][1].upper() != b"NOTES"):
            raise ValueError("Cannot identify this chart unambiguously. No file was changed.")
        self.header_end = starts[0].start()
        self.begin, self.end = starts[part].start(), notes[part].end()
        self.notes_at = notes[part].start()
        if self.end <= self.begin or (part + 1 < len(starts) and self.end > starts[part + 1].start()):
            raise ValueError("Unexpected chart section order.")
        self.header = read_fields(data, 0, self.header_end)
        self.local = read_fields(data, self.begin, self.end)
        if not ssc:
            at, end = notes[part].span(2)
            for name in ("STEPSTYPE", "DESCRIPTION", "DIFFICULTY", "METER", "RADARVALUES"):
                colon = re.search(rb"(?<!\\):", data[at:end])
                if not colon:
                    raise ValueError("Incomplete SM notes header.")
                self.local[name] = (at, at + colon.start())
                at += colon.end()
            self.local["NOTES"] = (at, end)

        def value(name):
            a, b = self.local.get(name, (0, 0))
            return catalog.decode(data[a:b]).strip()

        meta, rows = self.sections[part]
        self.meta = meta
        self.layout = value("STEPSTYPE").lower()
        self.difficulty = legacy.difficulty(value("DIFFICULTY"))
        self.meter = value("METER")
        self.rows = value("NOTES").upper()
        if (self.layout not in steps.LANES or self.layout != meta.get("STEPSTYPE", "").lower()
                or self.rows.split() != rows.upper().split() or not self.meter.isdigit()
                or self.difficulty not in DIFFICULTIES):
            raise ValueError("Select a standard Dance or Pump chart with a named difficulty and numeric meter.")
        self.width = steps.LANES[self.layout]
        self.events = validate_rows(self.rows, self.width)
        self.timing = {}
        for name in TIMING:
            text = meta.get(name, meta.get("FREEZES") if name == "STOPS" else None)
            if text or name in ("BPMS", "OFFSET"):
                self.timing[name] = timing_value(name, text or ("0" if name == "OFFSET" else ""))

    def local_timing(self, name):
        return "BPMS" in self.local or name in self.local

    def source(self, title, music):
        # Present one chart as a virtual SSC. The original file, filenames and
        # video cues never pass through SMEditor's whole-file serializer.
        title = re.sub(r"[#;\\/\r\n<>]", " ", title)
        fields = dict(VERSION="0.83", TITLE=title, MUSIC=music, **self.timing,
                      NOTEDATA="", STEPSTYPE=self.layout, DIFFICULTY=self.difficulty,
                      METER=self.meter, NOTES="\n" + self.rows)
        return "".join(f"#{key}:{value};\n" for key, value in fields.items())

    def revise(self, changes, copy):
        if not isinstance(changes, dict) or set(changes) - {"rows", "baseline", "difficulty", "meter", "timing"}:
            raise ValueError("Unknown chart change.")
        edits = []
        difficulty = changes.get("difficulty", self.difficulty)
        meter = changes.get("meter", self.meter)
        if difficulty not in DIFFICULTIES or not isinstance(meter, str) or not re.fullmatch(r"[0-9]{1,3}", meter):
            raise ValueError("Choose a difficulty and an integer meter from 1 to 999.")
        if (copy or difficulty != self.difficulty) and any(
                t.get("STEPSTYPE", "").lower() == self.layout and legacy.difficulty(t.get("DIFFICULTY", "")) == difficulty
                for t, _ in self.sections):
            raise ValueError("That difficulty already exists for this layout. Choose a different one.")
        if int(meter) < 1 and (meter != self.meter or copy):
            raise ValueError("The meter must be positive.")

        def patch(span, text):
            start, end = span
            original = self.raw[start:end]
            if original.strip():
                start += len(original) - len(original.lstrip())
                end -= len(original) - len(original.rstrip())
            edits.append((start, end, text.encode("ascii").replace(b"\n", self.newline)))

        if difficulty != self.difficulty:
            patch(self.local["DIFFICULTY"], difficulty)
        if meter != self.meter:
            patch(self.local["METER"], meter)
            if "METERF" in self.local:
                patch(self.local["METERF"], meter)
        if "rows" in changes:
            if validate_rows(changes.get("baseline"), self.width) != self.events:
                raise ValueError("SMEditor could not reproduce all original steps. The file was left untouched.")
            rows = changes["rows"].replace("\r\n", "\n").strip() if isinstance(changes["rows"], str) else ""
            if validate_rows(rows, self.width) != self.events:
                patch(self.local["NOTES"], rows)
        timing = changes.get("timing", {})
        if not isinstance(timing, dict):
            raise ValueError("Invalid timing changes.")
        for name, text in timing.items():
            value = timing_value(name, text)
            if not self.ssc and name not in ("OFFSET", "BPMS", "STOPS", "TIMESIGNATURES"):
                raise ValueError(f"Editing {name} requires SSC.")
            local = self.local_timing(name)
            if copy and not local:
                raise ValueError("Save shared timing changes before copying this difficulty.")
            fields = self.local if local else self.header
            if name == "STOPS" and "FREEZES" in fields and name not in fields:
                name = "FREEZES"
            if name in fields:
                patch(fields[name], value)
            else:
                at = self.notes_at if local else self.header_end
                edits.append((at, at, f"#{name}:{value};".encode("ascii") + self.newline))

        if copy:
            chunk = self.raw[self.begin:self.end]
            new = apply_spans(chunk, [(a-self.begin, b-self.begin, v) for a, b, v in edits])
            revised = self.raw + self.newline * 2 + new + self.newline
            target = len(self.sections)
        else:
            revised = apply_spans(self.raw, edits)
            target = None
        if len(revised) > 16 * 1024 ** 2:
            raise ValueError("The edited file exceeds 16 MiB.")
        if revised == self.raw:
            raise ValueError("No changes to save.")
        return revised, target


def checked_file(library, song, data):
    key = data.get("key")
    if not isinstance(key, str) or not re.fullmatch(r"\d{1,5}/\d{1,5}", key):
        raise ValueError("Invalid chart selection.")
    index, part = map(int, key.split("/"))
    if index >= len(song["charts"]) or catalog.suffix(song["charts"][index]) not in legacy.FORMATS:
        raise ValueError("Choose an SSC, SMA, SM or DWI file.")
    folder = library.folder(song)
    if data.get("stamp") != song["stamp"] or catalog.listing(folder)[1] != song["stamp"]:
        raise ValueError(STALE)
    file = catalog.local_file(folder, song["charts"][index])
    raw = catalog.read_chart(file)
    if file.name == song["chart"] and catalog.digest(raw) != song["chart_hash"]:
        raise ValueError(STALE)
    return file, raw, part


def revision(raw, key):
    return catalog.digest(key + ":" + catalog.digest(raw))


def destination(file, song):
    """There must be only one active SSC. An alternate can be exported separately."""
    if file.suffix.lower() == ".ssc":
        return file, False
    target = file.with_suffix(".ssc")
    primary = (file.name == song["chart"] and
               sum(catalog.suffix(n) == file.suffix.lower() for n in song["charts"]) == 1)
    conflicts = any(p.suffix.lower() == ".ssc" or p.name.casefold() == target.name.casefold()
                    for p in file.parent.iterdir())
    return target, not primary or conflicts


def can_undo(record, file):
    if not record or record.get("kind") != "chart":
        return False
    if record["chart"] == file.name:
        return True
    # A crash before publishing the new SSC or after unlinking it can leave
    # only the old source. Allow Undo to finish that journal safely.
    return (record.get("source") == file.name and record["state"] in ("pending", "restoring")
            and not file.with_suffix(".ssc").exists())


def open_chart(library, song, data, media):
    file, raw, part = checked_file(library, song, data)
    sheet = Sheet(legacy.to_ssc(raw, file.suffix.lower()), part, True)
    target, export = destination(file, song)
    _, record = install.latest(library, song)
    result = dict(hash=revision(raw, data["key"]), difficulty=sheet.difficulty, meter=sheet.meter,
                  destination=target.name, converting=target != file, exportOnly=export,
                  localTiming=[tag for tag in TIMING if sheet.local_timing(tag)],
                  undo=record["label"] if can_undo(record, file) else None,
                  undoConversion=bool(record and record.get("source")))
    music = ""
    try:
        name = sheet.meta.get("MUSIC") or song["music"]
        if not name or catalog.suffix(name) not in catalog.MUSIC:
            raise ValueError("No local music for this chart.")
        matches = [p.name for p in file.parent.iterdir() if p.name.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError("Cannot identify this chart’s local music.")
        track = catalog.local_file(file.parent, matches[0])
        if track.suffix.lower() in (".mp3", ".ogg", ".wav", ".flac"):
            result["audio"] = media.register(track)
            music = "audio" + track.suffix.lower()
        else:
            result["audio"] = media.music(track)["audio"]
            music = "audio.mp3"
    except (ValueError, OSError) as error:
        result["warning"] = str(error)
    result.update(source=sheet.source(song["title"], music), music=music)
    return result


def restore(file, raw, journal, record):
    before = catalog.read_chart(catalog.local_file(journal.parent, journal.with_suffix(".bak").name))
    if catalog.digest(before) != record["old"]:
        raise ValueError("The chart backup has changed.")
    if "source" in record:
        source = catalog.local_file(file.parent, record["source"])
        target = source.with_suffix(".ssc")
        if (source.suffix.lower() not in (".dwi", ".sm", ".sma") or target.name != record["chart"]
                or catalog.read_chart(source) != before):
            raise ValueError("The original chart changed after conversion. Both files were kept.")
        if file != source and (file != target or catalog.digest(raw) != record["new"]):
            raise ValueError("The converted SSC changed. Both files were kept.")
        install.save_record(journal, record, "restoring")
        if file == target:
            if catalog.read_chart(catalog.local_file(file.parent, target.name)) != raw:
                raise ValueError(STALE)
            target.unlink()
        elif target.exists() or target.is_symlink():
            raise ValueError(STALE)
    else:
        source = file
        if catalog.digest(raw) != record["new"] and not (record["state"] in ("pending", "restoring") and raw == before):
            raise ValueError("The file or backup has changed. Both were kept.")
        install.save_record(journal, record, "restoring")
        if raw != before:
            if catalog.read_chart(file) != raw:
                raise ValueError(STALE)
            install.atomic(file, before)
    install.save_record(journal, record, "undone")
    return source, int(record["key"].split("/")[1])


def revise(raw, fmt, part, changes, copy):
    sheet = Sheet(legacy.to_ssc(raw, fmt), part, True)
    revised, target = sheet.revise(changes, copy)
    index = part if target is None else target
    saved = Sheet(revised, index, True)
    if (len(saved.sections) != len(sheet.sections) + int(copy) or saved.layout != sheet.layout
            or saved.difficulty != changes.get("difficulty", sheet.difficulty)
            or saved.meter != changes.get("meter", sheet.meter)):
        raise ValueError("Could not verify the edited chart.")
    points = steps.timeline(saved.meta)
    steps.read_notes(saved.rows, saved.width, points)
    if fmt != ".ssc":
        # StepMania will prioritize this file over every old difficulty.
        # Refuse to activate a partial conversion, even for an unedited chart.
        for i, (meta, rows) in enumerate(saved.sections):
            if i != index and meta["STEPSTYPE"] in steps.LANES:
                try:
                    steps.read_notes(rows, steps.LANES[meta["STEPSTYPE"]], steps.timeline(meta))
                except ValueError as exc:
                    raise ValueError(f"Cannot verify difficulty {i + 1}. {exc}") from exc
    return revised, saved, index


def write(library, song, data, undo=False):
    file, raw, part = checked_file(library, song, data)
    if data.get("hash") != revision(raw, data["key"]):
        raise ValueError(STALE)
    journal, previous = install.latest(library, song)
    if undo:
        if not can_undo(previous, file) or previous["path"] != song["path"]:
            raise ValueError("Undo the most recent change to this song first.")
        result, index = restore(file, raw, journal, previous)
    else:
        if previous and previous["state"] != "installed":
            raise ValueError("Undo the interrupted change before saving again.")
        result, export = destination(file, song)
        if export != data.get("exportOnly", False):
            raise ValueError("The destination is no longer available. Reopen the chart to review the SSC export.")
        revised, saved, index = revise(raw, file.suffix.lower(), part, data["changes"], data.get("copy") is True)
        if export:
            return dict(download=result.name, content=revised.decode("utf-8"))

        storage = install.backup_dir(library, song)
        storage.mkdir(parents=True, exist_ok=True)
        journal = storage / f"{time.time_ns()}-{uuid.uuid4().hex[:16]}.json"
        record = dict(kind="chart", chart=result.name, path=song["path"], key=data["key"],
                      label=f"{result.name} · {saved.layout} · {saved.difficulty} {saved.meter}",
                      old=catalog.digest(raw), new=catalog.digest(revised))
        if result != file:
            record["source"] = file.name
        install.atomic(journal.with_suffix(".bak"), raw)
        install.save_record(journal, record, "pending")
        try:
            if (catalog.read_chart(file) != raw or catalog.listing(file.parent)[1] != song["stamp"]
                    or destination(file, song) != (result, False)):
                raise ValueError(STALE)
            if result != file:
                install.atomic(result, revised, create=True)
            else:
                install.atomic(result, revised)
        except Exception:
            install.save_record(journal, record, "undone")
            raise
        install.save_record(journal, record, "installed")
    updated = library.update(file.parent)
    # Conversion inserts the SSC at the front. Undo can shift every index again.
    return dict(song=updated, key=f"{updated['charts'].index(result.name)}/{index}")

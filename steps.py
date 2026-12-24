"""Read StepMania charts on demand without changing the library or the simfile."""
from itertools import groupby
import math
import re

import legacy
from catalog import MUSIC, decode, local_file, read_chart, suffix


LANES = {"dance-single": 4, "dance-solo": 6, "dance-double": 8, "pump-single": 5, "pump-double": 10}
HEADS = {"1": "Tap", "2": "Hold", "4": "Roll", "L": "Lift", "M": "Mine", "A": "Tap", "F": "Fake"}
ROWS = 48  # StepMania rows per beat


def sections(raw):
    """Yield independent SSC sections or the six fields of each SM NOTES tag."""
    text = re.sub(r"//[^\r\n]*", "", decode(raw))
    header = {}
    chart = None
    for field in re.split(r"(?<!\\);", text):
        name, _, value = field.strip().partition(":")
        name = name.strip().upper()
        value = value.strip()
        if name == "#NOTEDATA":
            chart = {}
        elif name in ("#NOTES", "#NOTES2"):
            if chart is not None:
                # A split SSC timing track inherits the song offset, but has
                # its own tempo, freezes and beat ranges.
                inherited = header
                if chart.get("BPMS"):
                    inherited = {"OFFSET": header.get("OFFSET"), "MUSIC": header.get("MUSIC")}
                yield {**inherited, **chart}, value
            else:
                parts = re.split(r"(?<!\\):", value, maxsplit=5)
                if len(parts) == 6:
                    layout, description, difficulty, meter, _, rows = parts
                    yield dict(header, STEPSTYPE=layout.strip(), DESCRIPTION=description.strip().replace(r"\:", ":"),
                               DIFFICULTY=difficulty.strip(), METER=meter.strip()), rows
        elif name.startswith("#"):
            target = chart if chart is not None else header
            target[name[1:]] = re.sub(r"\\([:;\\])", r"\1", value)


def options(folder, song, key=None):
    """Look up by catalog indices only. Do not accept filenames from the client."""
    error = None
    found = False
    for index, name in enumerate(song["charts"]):
        fmt = suffix(name)
        if fmt not in legacy.FORMATS or (key is not None and not key.startswith(f"{index}/")):
            continue
        try:
            raw = read_chart(local_file(folder, name))
            if fmt in (".sma", ".dwi"):
                raw = legacy.to_ssc(raw, fmt)
        except (ValueError, OSError) as exc:
            # A damaged alternate must not hide a playable primary file.
            error = f"Cannot read {name}. {exc}"
            continue
        for part, (tags, data) in enumerate(sections(raw)):
            layout = tags.get("STEPSTYPE", "").lower()
            if not layout or not data:
                continue
            if layout not in LANES:
                # Distinguish a recognized simfile from a missing chart, but
                # still offer every usable difficulty from the other files.
                error = error or f"Found {name}, but Studio does not support the {layout[:48]} layout."
                continue
            choice = dict(key=f"{index}/{part}", file=name, layout=layout,
                          difficulty=tags.get("DIFFICULTY", ""), meter=tags.get("METER", ""),
                          description=tags.get("CHARTNAME") or tags.get("DESCRIPTION", ""))
            found = True
            yield choice, tags, data
    if not found and error:
        raise ValueError(error)


def choices(folder, song):
    return [choice for choice, _, _ in options(folder, song)]


def number(value):
    result = float(value)
    if not math.isfinite(result) or abs(result) > 1e8:
        raise ValueError("Invalid timing value in this chart.")
    return result


def segments(tags, name):
    values = {}
    for item in tags.get(name, "").split(","):
        if not item.strip():
            continue
        beat, _, value = item.partition("=")
        row = round(number(beat) * ROWS)
        amount = number(value)
        if row < 0 or amount < 0 or (name == "BPMS" and amount < 0.001):
            raise ValueError(f"Unsupported {name} timing. Choose another chart.")
        values[row] = amount
    return values


def timeline(tags):
    """Each event has a delay before the hit and a stop after it. Warps take zero time."""
    bpms = segments(tags, "BPMS")
    if not bpms:
        raise ValueError("This chart has no BPM timing.")
    stops = segments(tags, "STOPS" if "STOPS" in tags else "FREEZES")
    delays = segments(tags, "DELAYS")
    warps = segments(tags, "WARPS")
    fakes = segments(tags, "FAKES")
    rows = {0, *bpms, *stops, *delays, *warps, *fakes}
    for ranges in (warps, fakes):
        rows.update(row + round(length * ROWS) for row, length in ranges.items())
    points = []
    bpm = bpms[min(bpms)]
    after = -number(tags.get("OFFSET") or "0")
    previous = warp_end = fake_end = 0
    slope = 0
    for row in sorted(rows):
        arrival = after + (row - previous) / ROWS * slope
        hit = arrival + delays.get(row, 0)
        after = hit + stops.get(row, 0)
        bpm = bpms.get(row, bpm)
        warp_end = max(warp_end, row + round(warps.get(row, 0) * ROWS))
        fake_end = max(fake_end, row + round(fakes.get(row, 0) * ROWS))
        slope = 0 if row < warp_end else 60 / bpm
        points.append(dict(beat=row / ROWS, arrival=arrival, hit=hit, after=after,
                           slope=slope, bpm=bpm, fake=row < fake_end))
        previous = row
    return points


def read_notes(data, columns, points, *, include_hidden=False):
    notes = []
    holds = {}
    event = 0
    # Keysound indices and attack payloads belong to the preceding lane.
    data = re.sub(r"\[[^\]]*\]|\{[^}]*\}", "", data.upper())
    for measure, block in enumerate(data.split(",")):
        rows = block.split()
        for i, row in enumerate(rows):
            if len(row) != columns or len(rows) > 4 * ROWS:
                raise ValueError(f"Unexpected note layout in measure {measure + 1}.")
            beat = measure * 4 + round(i * 4 * ROWS / len(rows)) / ROWS
            while event + 1 < len(points) and points[event + 1]["beat"] <= beat:
                event += 1
            point = points[event]
            warped = not point["slope"] and (beat != point["beat"] or point["after"] == point["arrival"])
            for col, symbol in enumerate(row):
                if symbol == "3":
                    head = holds.pop(col, None)
                    # StepMania skips stray tails (including in Springtime Challenge).
                    if head is not None:
                        head["hold"] = beat - head["beat"]
                elif symbol in HEADS:
                    note = dict(beat=beat, col=col, type=HEADS[symbol])
                    if symbol in "24":
                        holds[col] = note
                    if warped or point["fake"] or symbol == "F":
                        if not include_hidden:
                            continue
                        # AutoGen assigns lanes before the gameplay timing filter.
                        note["hidden"] = True
                    notes.append(note)
                elif symbol not in "0K":
                    raise ValueError(f"Unknown note in measure {measure + 1}.")
    # Discard orphan heads just as NoteDataUtil does.
    notes = [n for n in notes if n["type"] not in ("Hold", "Roll") or "hold" in n]
    if not any(note["type"] != "Mine" and not note.get("hidden") for note in notes):
        raise ValueError("No playable steps in this chart.")
    return notes


def autogen_columns(notes, source, target):
    """StepMania AutoGen for Pump → Dance. Return a lane per visible source note, or -1.

    Adapted from NoteDataUtil.cpp (LoadOverlapped, LoadTransformedSlidingWindow
    and RemoveStretch). See web/footnotes/StepMania-LICENSE.txt.
    """
    result = [-1] * len(notes)
    lanes = [i % target for i in range(source)]
    last_source = [-1] * target
    last_end = [-ROWS] * target
    previous_measure = changes = offset = 0
    direction = 1
    holds = {}
    for beat, group in groupby(enumerate(notes), key=lambda pair: pair[1]["beat"]):
        row = round(beat * ROWS)
        measure = row // (4 * ROWS)
        if source < target and measure != previous_measure:
            # Pump Single → Dance Double slides one lane every four occupied
            # measure changes. Defer the shift while a hold crosses this row.
            previous_measure = measure
            changes += 1
            if changes >= 4 and not any(start < row - 1 and end >= row for start, end in holds.values()):
                changes = 0
                offset += direction
                if offset in (0, target - source):
                    direction *= -1

        placed = {}
        for index, note in group:
            col = note["col"]
            end = row + round(note.get("hold", 0) * ROWS)
            if source < target:
                dest = col + offset
                if end > row:
                    holds[col] = (row, end)
            else:
                # The engine uses the tail of a hold or roll for both the
                # one-beat conflict check and the lane's last use.
                dest = lanes[col]
                if last_source[dest] != col and end - last_end[dest] < ROWS:
                    for candidate in range(target):
                        if last_end[candidate] < last_end[dest]:
                            dest = candidate
                    lanes[col] = dest
                    if end - last_end[dest] < ROWS:
                        continue
                last_source[dest] = col
                last_end[dest] = end
            # SetTapNote replaces an earlier note on the same row and lane.
            placed[dest] = index

        # Dance Double accepts four-lane spans starting at 0, 1, 3 or 4.
        # On an overextended jump only the leftmost ordinary tap survives.
        if target == 8 and len(placed) > 1:
            left, right = min(placed), max(placed)
            if not any(start <= left and right < start + 4 for start in (0, 1, 3, 4)):
                taps = [dest for dest in sorted(placed) if notes[placed[dest]]["type"] == "Tap"]
                for dest in taps[1:]:
                    del placed[dest]
        for dest, index in placed.items():
            result[index] = dest
    return [dest for note, dest in zip(notes, result) if not note.get("hidden")]


def preview(folder, song, key, media):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9]+/[0-9]+", key):
        raise ValueError("Invalid chart selection.")
    for choice, tags, data in options(folder, song, key):
        if choice["key"] != key:
            continue
        points = timeline(tags)
        pump = choice["layout"].startswith("pump-")
        columns = LANES[choice["layout"]]
        notes = read_notes(data, columns, points, include_hidden=pump)
        result = dict(**choice, points=points, notes=notes)
        if pump:
            # Only the columns differ. Keep one copy of the music, timing
            # and note data so the browser can switch layouts during playback.
            result["autogen"] = {layout: autogen_columns(notes, columns, LANES[layout])
                                 for layout in ("dance-single", "dance-double")}
            result["notes"] = [note for note in notes if not note.get("hidden")]
        name = tags.get("MUSIC") or song["music"]
        try:
            if not name or suffix(name) not in MUSIC:
                raise ValueError("This chart has no local music file.")
            matches = [f.name for f in folder.iterdir() if f.name.casefold() == name.casefold()]
            if len(matches) != 1:
                raise ValueError("Cannot identify the music file for this chart.")
            result.update(media.music(local_file(folder, matches[0])))
        except (OSError, ValueError) as exc:
            result["music_error"] = str(exc)
        return result
    raise ValueError("Chart unavailable. Reopen the song or rescan the library.")

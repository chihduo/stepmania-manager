"""Translate legacy simfiles into complete SSC documents in memory.

Timing units and DWI row conventions follow StepMania's NotesLoaderDWI,
NotesLoaderSM and NotesLoaderSMA. See web/footnotes/StepMania-LICENSE.txt.
"""
import math
import re

from catalog import decode


FORMATS = (".ssc", ".sma", ".sm", ".dwi")
DIFFICULTIES = ("Beginner", "Easy", "Medium", "Hard", "Challenge", "Edit")
MAX_SIZE = 16 * 1024 * 1024
DWI_LAYOUTS = {"SINGLE": "dance-single", "DOUBLE": "dance-double",
               "COUPLE": "dance-couple", "SOLO": "dance-solo"}
# Direction names are the DWI keypad symbols, including C and D for Solo.
DIRECTIONS = dict(zip("0123456789ABCDEFGHIJKLM",
                      ("", "24", "2", "26", "4", "", "6", "84", "8", "86", "82", "46",
                       "C", "D", "4C", "C2", "C8", "C6", "4D", "2D", "8D", "D6", "CD")))
# Number of 1/192-measure rows per symbol. Unmarked notes are eighths.
SERIES = {"(": (")", 12), "[": ("]", 8), "{": ("}", 3), "`": ("'", 1), "<": (">", 1)}
TIMING = {"OFFSET", "BPMS", "STOPS", "DELAYS", "WARPS", "FAKES", "TIMESIGNATURES",
          "TICKCOUNTS", "COMBOS", "SCROLLS", "SPEEDS", "LABELS"}
ALIASES = {"FREEZES": "STOPS", "TICKCOUNT": "TICKCOUNTS", "MULTIPLIER": "COMBOS",
           "SPEED": "SPEEDS", "BEATSPERMEASURE": "TIMESIGNATURES", "ANIMATIONS": "BGCHANGES"}


def difficulty(label):
    name = label.strip().lower()
    return {"basic":"Easy", "light":"Easy", "another":"Medium", "trick":"Medium",
            "standard":"Medium", "difficult":"Medium", "ssr":"Hard", "maniac":"Hard",
            "heavy":"Hard", "smaniac":"Challenge", "expert":"Challenge", "oni":"Challenge"}.get(
                name, name.capitalize())


def numeric(text):
    value = float(text)
    if not math.isfinite(value) or abs(value) > 1e8:
        raise ValueError("Invalid legacy timing value.")
    return value


def decimal(value):
    return format(value, ".12g") if value else "0"


def fields(raw, dwi):
    text = re.sub(r"//[^\r\n]*", "", decode(raw.removeprefix(b"\xef\xbb\xbf"))).replace("\r\n", "\n")
    for line in re.split(";" if dwi else r"(?<!\\);", text):
        if not line.strip():
            continue
        tag, colon, value = line.strip().partition(":")
        if not colon or not re.fullmatch(r"#[a-zA-Z0-9_]+", tag.strip()):
            raise ValueError("Incomplete legacy chart tag. Check the source file.")
        yield tag[1:].strip().upper(), value.strip()


def ssc_tag(name, value):
    return f"#{name}:{value};\n"


def chart(layout, description, level, meter, rows, timing, radar=""):
    level = difficulty(level)
    if level == "Hard" and description.lower() in ("smaniac", "challenge"):
        level = "Challenge"
    if not layout or not rows.strip() or not re.fullmatch(r"[0-9]{0,3}", meter):
        raise ValueError("Incomplete legacy difficulty. Check the meter and step data.")
    # Steps::TidyUpData falls back to the description and then the rating.
    if level not in DIFFICULTIES:
        level = description.capitalize()
    if level not in DIFFICULTIES:
        rating = int(meter or "1")
        level = "Beginner" if rating == 1 else "Easy" if rating <= 3 else "Medium" if rating <= 6 else "Hard"
    data = dict(NOTEDATA="", STEPSTYPE=layout, DESCRIPTION=description,
                CHARTNAME=description, CREDIT=description, DIFFICULTY=level, METER=meter or "1")
    if radar:
        data["RADARVALUES"] = radar
    data.update(timing)
    data["NOTES"] = "\n" + rows.strip() + "\n"
    return "".join(ssc_tag(key, value) for key, value in data.items())


def dwi_rows(mode, pads):
    """Decode each pad with its own clock, then combine events by exact row."""
    lanes = "4C28D6" if mode == "SOLO" else "4286"
    width = 8 if mode in ("DOUBLE", "COUPLE") else len(lanes)
    if len(pads) not in (1, 2) or (len(pads) == 2 and width != 8 and pads[1].strip()):
        raise ValueError("Unexpected DWI pad count.")
    events = {}
    for pad, stream in enumerate(pads):
        stream = "".join(stream.upper().split())
        row = i = 0
        end, stride, jump = "", 24, False
        while i < len(stream):
            symbol = stream[i]
            i += 1
            if symbol == "<":
                # In older DWI versions <...> with zeros meant 192nd notes.
                close = stream.find(">", i)
                if close < 0 or jump:
                    raise ValueError("Invalid DWI jump.")
                if "0" not in stream[i:close]:
                    jump = True
                    continue
            if symbol in SERIES:
                if end or jump:
                    raise ValueError("Overlapping DWI subdivisions.")
                end, stride = SERIES[symbol]
                continue
            if symbol == end:
                end, stride = "", 24
                continue
            if symbol == ">" and jump:
                jump = False
                taps = ""
            elif symbol in DIRECTIONS:
                taps = DIRECTIONS[symbol]
            else:
                raise ValueError(f"Unexpected DWI symbol {symbol!r}.")
            holds = ""
            if stream[i:i+1] == "!":
                if stream[i+1:i+2] not in DIRECTIONS:
                    raise ValueError("Invalid DWI hold.")
                holds = DIRECTIONS[stream[i+1]]
                i += 2
            for direction in taps + holds:
                if direction not in lanes:
                    raise ValueError("A diagonal DWI arrow requires a Solo chart.")
                if len(events) >= MAX_SIZE // (width + 1):
                    raise ValueError("DWI step data is too large.")
                values = events.setdefault(row, ["0"] * width)
                values[4 * pad + lanes.index(direction)] = "2" if direction in holds else "1"
            if not jump:
                row += stride
        if end or jump:
            raise ValueError("Unfinished DWI subdivision.")

    if not events:
        raise ValueError("No DWI notes found.")
    # DWI closes a hold at the next nonempty symbol in that column.
    active = set()
    strides = {}
    for row in sorted(events):
        values = events[row]
        measure = row // 192
        strides[measure] = math.gcd(strides.get(measure, 48), row)
        for col, value in enumerate(values):
            if value == "0":
                continue
            if col in active:
                values[col] = "3"
                active.remove(col)
            elif value == "2":
                active.add(col)
    if active:
        raise ValueError("Unfinished DWI hold.")
    # Use the coarsest exact subdivision in each measure, including empty ones.
    count = max(strides) + 1
    if (4 * count + sum(192 // step for step in strides.values())) * (width + 1) > MAX_SIZE:
        raise ValueError("Expanded DWI chart is too large.")
    measures = []
    blank = "0" * width
    for m in range(count):
        measures.append("\n".join("".join(events.get(m * 192 + row, blank))
                                  for row in range(0, 192, strides.get(m, 48))))
    return "\n,\n".join(measures)


def sample_time(text):
    parts = text.split(":")
    if len(parts) == 1:
        return numeric(text) / (1 if "." in text else 1000)
    total = 0
    for part in parts:
        total = total * 60 + numeric(part)
    return total


def dwi_document(tags):
    header = {}
    bpms, stops, charts = {}, {}, []
    for tag, value in tags:
        if tag in DWI_LAYOUTS:
            if value.count(":") not in (2, 3):
                raise ValueError(f"Invalid DWI {tag} chart. Check the difficulty, meter and pad data.")
            level, meter, *pads = value.split(":")
            rows = dwi_rows(tag, pads)
            charts.append(chart(DWI_LAYOUTS[tag], "", level, meter.strip(), rows, {}))
        elif tag == "FILE":
            header["MUSIC"] = re.sub(r"^(?:\.[\\/])+", "", value)
        elif tag == "GAP":
            header["OFFSET"] = decimal(-int(value) / 1000)
        elif tag == "BPM":
            bpms[0] = numeric(value)
        elif tag in ("CHANGEBPM", "BPMCHANGE", "FREEZE"):
            for item in value.split(","):
                if not item.strip():
                    continue
                position, amount = item.split("=")
                beat = numeric(position) / 4
                if tag == "FREEZE":
                    stops[beat] = numeric(amount) / 1000
                else:
                    bpms[beat] = numeric(amount)
        elif tag in ("SAMPLESTART", "SAMPLELENGTH") and value:
            seconds = sample_time(value)
            if tag == "SAMPLELENGTH" and 0 < seconds < 1:
                seconds *= 1000
            header[tag] = decimal(seconds)
        elif tag == "DISPLAYBPM":
            header[tag] = value.replace("..", ":")
        elif tag in ("TITLE", "SUBTITLE", "ARTIST", "GENRE", "CDTITLE", "BANNER", "BACKGROUND",
                     "CREDIT", "TITLETRANSLIT", "ARTISTTRANSLIT", "SUBTITLETRANSLIT"):
            header[tag] = value.replace("\\", "\\\\").replace(":", r"\:")
        elif tag.startswith("BGCHANGES") or tag in ("FGCHANGES", "ANIMATIONS"):
            raise ValueError("Nonstandard DWI background instructions cannot be converted safely.")
    if "TITLE" in header and "SUBTITLE" not in header:
        # NotesLoader::GetMainAndSubTitlesFromFullTitle tries these in order.
        for separator in ("\t", " -", " ~", " (", " ["):
            pos = header["TITLE"].find(separator)
            if pos >= 0:
                header["TITLE"], header["SUBTITLE"] = header["TITLE"][:pos], header["TITLE"][pos+1:]
                break
    for key, changes in (("BPMS", bpms), ("STOPS", stops)):
        if changes:
            header[key] = ",".join(f"{decimal(b)}={decimal(v)}" for b, v in sorted(changes.items()))
    return header, charts


def sma_value(tag, value, resolution):
    """Translate SMA row positions and legacy timing fields to SSC units."""
    if not value or tag == "OFFSET":
        return value
    converted = []
    for entry in value.split(","):
        if not entry.strip():
            continue
        parts = [p.strip() for p in entry.split("=")]
        if len(parts) < 2:
            raise ValueError(f"Invalid {tag} timing entry.")
        pos = parts[0].strip("rR")
        if pos != parts[0]:
            parts[0] = decimal(numeric(pos) / resolution)
        if tag == "BEATSPERMEASURE":
            parts = parts[:2] + ["4"]
        elif tag == "MULTIPLIER":
            # SMA can also store life multipliers that StepMania ignores.
            parts = parts[:2] if len(parts) in (2, 4) else parts[:3]
        elif tag == "SPEED":
            duration = parts[2] if len(parts) > 2 else ("4" if converted else "0")
            length = duration.strip("sS")
            parts = parts[:2] + [length, "1" if length != duration else "0"]
        converted.append("=".join(parts))
    return ",".join(converted)


def sm_document(tags, sma):
    header, blocks = {}, []
    resolution = 48
    # In the game's SMA loader, repeated ROWSPERBEAT tags delimit tempo
    # blocks. BPMs and stops are buffered for the next NOTES. Other timing
    # goes directly to the most recently opened chart (the song at first).
    tags = list(tags)
    split = sma and sum(key == "ROWSPERBEAT" for key, _ in tags) > 1
    tempo, current = {}, header
    have_grid = False
    for key, value in tags:
        if key in ("VERSION", "SMAVERSION"):
            continue
        if key == "NOTEDATA":
            raise ValueError("Unexpected SSC section in a legacy file.")
        if key == "ROWSPERBEAT":
            if not sma:
                raise ValueError("Unexpected SMA timing in an SM file.")
            if have_grid:
                current.update(tempo)
            else:
                resolution = int(value.split(",")[0].split("=")[-1])
                if not 1 <= resolution <= 1000000:
                    raise ValueError("Invalid SMA rows per beat.")
                have_grid = True
            continue
        if key in ("NOTES", "NOTES2"):
            parts = re.split(r"(?<!\\):", value, maxsplit=5)
            if len(parts) != 6:
                raise ValueError("Incomplete SM or SMA difficulty.")
            if split:
                current = dict(tempo, OFFSET="0")
                if not current.get("BPMS"):
                    raise ValueError("Incomplete SMA timing block. Check the chart BPMs.")
            blocks.append((parts, current if split else {}))
            continue
        name = ALIASES.get(key, key)
        if sma and name == "PREVIEW":
            name = "PREVIEWVID"
        target = header
        if split and name in ("BPMS", "STOPS"):
            target = tempo
        elif split and name in TIMING:
            target = current
        if name in TIMING or (sma and (name.startswith("BGCHANGES") or name == "FGCHANGES")):
            value = sma_value(key, value, resolution)
        if not value and name in TIMING:
            if target is tempo:
                target.pop(name, None)
            continue
        if name in target and target[name] != value and not (split and name in TIMING):
            raise ValueError(f"Conflicting {key} tags. Cannot determine which one to keep.")
        target[name] = value
    charts = []
    for parts, timing in blocks:
        layout, description, level, meter, radar, rows = (p.strip() for p in parts)
        charts.append(chart(layout.lower(), description, level, meter, rows, timing, radar))
    return header, charts


def to_ssc(raw, fmt):
    """Create the entire song, never just the selected difficulty."""
    if fmt == ".ssc":
        return raw
    if fmt not in FORMATS:
        raise ValueError("Unsupported chart format.")
    tags = fields(raw, fmt == ".dwi")
    if fmt == ".dwi":
        header, charts = dwi_document(tags)
    else:
        header, charts = sm_document(tags, fmt == ".sma")
    if not charts:
        raise ValueError("No difficulties found.")
    if not header.get("BPMS"):
        raise ValueError("This chart has no BPM timing.")
    song = "#VERSION:0.83;\n" + "".join(ssc_tag(k, v) for k, v in header.items())
    result = (song + "\n" + "\n".join(charts)).encode("utf-8")
    if len(result) > MAX_SIZE:
        raise ValueError("Converted chart exceeds 16 MiB.")
    return result

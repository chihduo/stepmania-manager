"""Install a verified cut with a reversible per-song journal."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from catalog import CHARTS, digest, listing, local_file, patch, read_chart, suffix


def hash_file(file):
    h = hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            if path.exists():
                shutil.copymode(path, temp)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def backup_dir(catalog, song):
    base = catalog.game / "StepMania-Video-Backups" / song["id"]
    if base.resolve() != base:
        raise ValueError("The backup folder is linked.")
    return base


def latest(catalog, song):
    folder = backup_dir(catalog, song)
    for file in sorted(folder.glob("*.json"), reverse=True):
        if file.is_symlink() or not re.fullmatch(r"\d+-[0-9a-f]{16}", file.stem):
            continue
        record = json.loads(file.read_text(encoding="utf-8"))
        if record["state"] != "undone":
            return file, record
    return None, None


def save_record(file, record, state):
    record["state"] = state
    atomic(file, json.dumps(record, ensure_ascii=False, indent=2).encode())


def install(catalog, song, clip, details):
    folder = catalog.fresh(song)
    _, previous = latest(catalog, song)
    if previous and previous["state"] != "installed":
        raise ValueError("An earlier operation was interrupted. Undo it before continuing.")
    chart = local_file(folder, song["chart"])
    original = read_chart(chart)
    if digest(original) != song["chart_hash"]:
        raise ValueError("The chart changed. Rescan the library.")
    token = uuid.uuid4().hex[:16]
    name = "vm-" + token + ".mp4"
    revised = patch(original, name)
    storage = backup_dir(catalog, song)
    storage.mkdir(parents=True, exist_ok=True)
    journal = storage / f"{time.time_ns()}-{token}.json"
    destination = folder / name
    if shutil.disk_usage(folder).free < clip.stat().st_size + 2 * len(original) + 1024 * 1024:
        raise ValueError("Insufficient free space to install this clip.")
    record = dict(path=song["path"], chart=chart.name, old=digest(original),
                  new=digest(revised), movie=name, checksum=hash_file(clip), details=details)
    atomic(journal.with_suffix(".bak"), original)
    save_record(journal, record, "pending")
    made = False
    try:
        # Never reuse an existing movie name. Switch the chart only after copy verification.
        with destination.open("xb") as target, clip.open("rb") as source:
            made = True
            shutil.copyfileobj(source, target, 1024 * 1024)
            target.flush()
            os.fsync(target.fileno())
        if hash_file(destination) != record["checksum"] or read_chart(chart) != original:
            raise ValueError("Movie copy failed verification or chart changed during install.")
        atomic(chart, revised)
    except Exception:
        if made:
            destination.unlink(missing_ok=True)
        save_record(journal, record, "undone")
        raise
    save_record(journal, record, "installed")
    return catalog.update(folder)


def undo(catalog, song):
    folder = catalog.folder(song)
    journal, record = latest(catalog, song)
    if record and record.get("kind") == "chart":
        raise ValueError("Undo the latest chart save in Edit charts first.")
    if not record or record["path"] != song["path"] or record["chart"] != song["chart"]:
        raise ValueError("No matching backup for this chart.")
    name = "vm-" + journal.stem.split("-")[1] + ".mp4"
    if name != record["movie"]:
        raise ValueError("Invalid movie manifest.")
    original = read_chart(local_file(journal.parent, journal.with_suffix(".bak").name))
    expected = patch(original, name)
    if digest(original) != record["old"] or digest(expected) != record["new"]:
        raise ValueError("The original backup changed.")
    chart = local_file(folder, song["chart"])
    now = read_chart(chart)
    if now != expected and not (record["state"] in ("pending", "restoring") and now == original):
        raise ValueError("The chart changed since installation. Both versions were kept.")
    movie = folder / name
    if movie.is_symlink() or (movie.exists() and hash_file(movie) != record["checksum"]):
        raise ValueError("The installed movie changed. Both versions were kept.")
    # A chart added since the last snapshot may now depend on this movie.
    names, _ = listing(folder)
    for other in names:
        if other == chart.name or suffix(other) not in CHARTS:
            continue
        if name.encode() in read_chart(local_file(folder, other)).lower():
            raise ValueError("Another chart now uses this movie. Both versions were kept.")
    save_record(journal, record, "restoring")
    if now != original:
        atomic(chart, original)
    movie.unlink(missing_ok=True)
    save_record(journal, record, "undone")
    return catalog.update(folder)

"""Install a verified cut with a reversible per-song journal."""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from catalog import CHARTS, MOVIES, child_path, decode, digest, listing, local_file, patch, playback, read_chart, suffix


def hash_file(file):
    h = hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic(path, content, *, create=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            if create:
                # Publish the complete file only if the name is still free.
                try:
                    os.link(temp, path)
                except OSError as exc:
                    if exc.errno not in (errno.EPERM, errno.EACCES, errno.ENOSYS, errno.ENOTSUP):
                        raise
                    # Some Windows removable drives do not support hard links.
                    # Exclusive creation still protects an existing destination.
                    with path.open("xb") as dest:
                        try:
                            dest.write(content)
                            dest.flush()
                            os.fsync(dest.fileno())
                        except OSError:
                            if os.path.samestat(os.fstat(dest.fileno()), path.lstat()):
                                path.unlink()
                            raise
            else:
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


def check_other_charts(folder, chart, movie):
    # A chart added since the last snapshot may depend on this movie.
    names, _ = listing(folder)
    for other in names:
        if other == chart.name or suffix(other) not in CHARTS:
            continue
        if movie.casefold() in decode(read_chart(local_file(folder, other))).casefold():
            raise ValueError("Another chart now uses this movie. Both versions were kept.")


def dwi_restore_pair(folder, journal, record):
    """Return the verified backup and its unused destination, including after a crash."""
    previous = record["previous_movie"]
    archive = journal.with_suffix(".movie")
    if archive.is_symlink():
        raise ValueError("The DWI movie backup is linked.")
    if previous is None:
        if archive.exists():
            raise ValueError("Unexpected DWI movie backup.")
        return None
    name = previous["name"]
    target = child_path(folder, name)
    if suffix(name) not in MOVIES or name.casefold() == record["movie"].casefold() or target.is_symlink():
        raise ValueError("Invalid DWI movie destination.")
    if not archive.exists() and record["state"] in ("pending", "restoring"):
        # Interrupted before the old movie moved out, or after it moved back.
        if target.is_file() and hash_file(target) == previous["checksum"]:
            return None
    if not archive.is_file() or hash_file(archive) != previous["checksum"]:
        raise ValueError("The original DWI movie backup is missing or changed.")
    if target.exists():
        raise ValueError("A file now occupies the original DWI movie path. Both versions were kept.")
    return archive, target


def _check_source(catalog, song, previous):
    """Shared read-only checks. Always repeat them immediately before writing."""
    folder = catalog.fresh(song)
    if previous and previous["state"] != "installed":
        raise ValueError("An earlier operation was interrupted. Undo it before continuing.")
    chart = local_file(folder, song["chart"])
    original = read_chart(chart)
    if digest(original) != song["chart_hash"]:
        raise ValueError("The chart changed. Rescan the library.")
    if suffix(chart.name) == ".dwi" and song["movies"]:
        check_other_charts(folder, chart, song["movies"][0])
    return folder, chart, original


def preflight(catalog, song, previous):
    """Simulate a replacement on the current bytes without creating a backup or movie."""
    _, chart, original = _check_source(catalog, song, previous)
    if suffix(chart.name) == ".dwi":
        return None
    patch(original, "vm-0000000000000000.mp4", movie_names=song["movies"])
    return playback(original, song["movies"])


def install(catalog, song, clip, details, *, playback=None):
    """With no replacement clip, journal only a change to the existing movie cue."""
    _, previous = latest(catalog, song)
    folder, chart, original = _check_source(catalog, song, previous)
    token = uuid.uuid4().hex[:16]
    settings_only = clip is None
    name = song["video"] if settings_only else "vm-" + token + ".mp4"
    dwi = suffix(chart.name) == ".dwi"
    if dwi and (settings_only or playback is not None):
        raise ValueError("DWI backgrounds always start at beat zero and play once.")
    if settings_only:
        if not name or name not in song["movies"]:
            raise ValueError("Choose a movie to install first.")
        local_file(folder, name)
    # Remember the local names that disambiguate comma separators. Undo
    # must still interpret the original bytes if the directory changes.
    comma_names = [n for n in song["movies"] if "," in n]
    revised = original if dwi else patch(original, name, playback, keep_movie=settings_only,
                                         movie_names=comma_names)
    if settings_only and revised == original:
        raise ValueError("The background settings are unchanged.")
    storage = backup_dir(catalog, song)
    storage.mkdir(parents=True, exist_ok=True)
    journal = storage / f"{time.time_ns()}-{token}.json"
    destination = folder / name
    copy_size = 0 if settings_only else clip.stat().st_size
    if shutil.disk_usage(folder).free < copy_size + 2 * len(original) + 1024 * 1024:
        raise ValueError("Insufficient free space to install this clip.")
    record = dict(path=song["path"], chart=chart.name, old=digest(original),
                  new=digest(revised), movie=name, details=details, playback=playback)
    if comma_names:
        record["comma_names"] = comma_names
    if settings_only:
        record["kind"] = "playback"
    else:
        record["checksum"] = hash_file(clip)
    if dwi:
        record.update(kind="dwi", previous_movie=None)
        if song["movies"]:
            prior = local_file(folder, song["movies"][0])
            record["previous_movie"] = dict(name=prior.name, checksum=hash_file(prior))
    atomic(journal.with_suffix(".bak"), original)
    save_record(journal, record, "pending")
    made = False
    try:
        if settings_only:
            if listing(folder)[1] != song["stamp"] or read_chart(chart) != original:
                raise ValueError("The chart changed. Reopen this song.")
        else:
            # Never reuse an existing movie name. Switch the chart only after copy verification.
            with destination.open("xb") as target, clip.open("rb") as source:
                made = True
                shutil.copyfileobj(source, target, 1024 * 1024)
                target.flush()
                os.fsync(target.fileno())
            if hash_file(destination) != record["checksum"] or read_chart(chart) != original:
                raise ValueError("Movie copy failed verification or chart changed during install.")
        if dwi:
            # StepMania selects a DWI movie only when exactly one is present.
            # Keep the old one until the replacement has passed verification.
            movies = {p.name for p in folder.iterdir() if suffix(p.name) in MOVIES}
            if movies != {name, *song["movies"]} or len(movies) > 2:
                raise ValueError("The DWI movie list changed or contains a link. Rescan the library.")
            if record["previous_movie"]:
                archive = journal.with_suffix(".movie")
                if (archive.exists() or archive.is_symlink() or prior.is_symlink()
                        or hash_file(prior) != record["previous_movie"]["checksum"]):
                    raise ValueError("The original DWI movie or its backup path changed.")
                prior.rename(archive)
        else:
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
    settings_only = record.get("kind") == "playback"
    name = record["movie"] if settings_only else "vm-" + journal.stem.split("-")[1] + ".mp4"
    if name != record["movie"]:
        raise ValueError("Invalid movie manifest.")
    original = read_chart(local_file(journal.parent, journal.with_suffix(".bak").name))
    dwi = suffix(song["chart"]) == ".dwi"
    if dwi != (record.get("kind") == "dwi"):
        raise ValueError("The movie backup does not match the chart format.")
    expected = original if dwi else patch(original, name, record.get("playback"), keep_movie=settings_only,
                                          movie_names=record.get("comma_names", ()))
    if digest(original) != record["old"] or digest(expected) != record["new"]:
        raise ValueError("The original backup changed.")
    chart = local_file(folder, song["chart"])
    now = read_chart(chart)
    if now != expected and not (record["state"] in ("pending", "restoring") and now == original):
        raise ValueError("The chart changed since installation. Both versions were kept.")
    if settings_only:
        # The original movie is user-owned. Undo only the chart bytes.
        save_record(journal, record, "restoring")
        if now != original:
            atomic(chart, original)
        save_record(journal, record, "undone")
        return catalog.update(folder)
    movie = folder / name
    if movie.is_symlink() or (movie.exists() and hash_file(movie) != record["checksum"]):
        raise ValueError("The installed movie changed. Both versions were kept.")
    check_other_charts(folder, chart, name)
    restore = dwi_restore_pair(folder, journal, record) if dwi else None
    save_record(journal, record, "restoring")
    if restore:
        archive, target = restore
        archive.rename(target)
    if now != original:
        atomic(chart, original)
    movie.unlink(missing_ok=True)
    save_record(journal, record, "undone")
    return catalog.update(folder)

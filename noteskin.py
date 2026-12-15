"""Read only the known PNG sheets of StepMania's default Dance and Pump skins."""
from pathlib import Path
import struct


def _sheets():
    mine = ("common/common/_mine (doubleres).png", 128, 128)
    dance = {"mine": mine}
    for name, width, height in (("arrow 1x8", 128, 1024), ("circle", 16, 16),
                                ("receptor", 128, 128), ("rflash", 148, 148)):
        dance[name.split()[0]] = (f"dance/default/_{name} (doubleres).png", width, height)
    for kind in ("Hold", "Roll"):
        for part in ("TopCap", "Body", "BottomCap"):
            for state in ("Active", "Inactive"):
                file = f"Down {kind} {part} {state} (doubleres).png"
                dance[kind + part + state] = ("dance/default/" + file, 128, 64)

    pump = {"mine": mine, "outline": ("pump/default/Center Outline Receptor.png", 256, 64)}
    for col, button in enumerate(("DownLeft", "UpLeft", "Center", "UpRight", "DownRight")):
        base = f"pump/default/{button} "
        if col <= 2:  # The right taps and targets mirror the left ones.
            pump[f"tap{col}"] = (base + "Tap Note 3x2.png", 192, 128)
            pump[f"receptor{col}"] = (base + "Ready Receptor 1x3.png", 64, 192)
        pump[f"body{col}"] = (base + "Hold Body Active 6x1.png", 384, 64)
        pump[f"cap{col}"] = (base + "Hold BottomCap Active 6x1.png", 384, 64)
    return {"dance": dance, "pump": pump}


SHEETS = _sheets()


def texture(game: Path, layout: str, key: str) -> Path | None:
    sheet = SHEETS[layout].get(key)
    if not sheet:
        return None
    name, width, height = sheet
    path = game / "NoteSkins" / name
    try:
        # Never follow a link outside the installation or serve renamed files.
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 2**20:
            return None
        with path.open("rb") as stream:
            if stream.read(24) == b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", width, height):
                return path
    except (OSError, RuntimeError):
        pass
    return None


def manifest(game: Path, layout: str) -> dict[str, str]:
    keys = SHEETS[layout]
    if not all(texture(game, layout, key) for key in keys):
        return {}
    return {key: f"noteskin/{layout}/{key}" for key in keys}

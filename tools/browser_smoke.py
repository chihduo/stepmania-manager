"""Exercise the manager in Chrome using only disposable song folders."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import wave
from unittest import mock
from zipfile import ZipFile

from bundle import build


def fixtures(game):
    folder = game / "Songs" / "Dance pack" / "Test Song"
    folder.mkdir(parents=True)
    (folder / "Song.ssc").write_bytes(
        b"#TITLE:Test Song;\r\n#SUBTITLE:Club Mix;\r\n#ARTIST:Demo;\r\n#MUSIC:test.mp3;\r\n#OFFSET:0.250;\r\n"
        b"#BGCHANGES:0=demo.mp4=1=0=0=0;\r\n#BPMS:0=120,8=150;\r\n"
        b"#NOTEDATA:;\r\n#STEPSTYPE:dance-single;\r\n#DIFFICULTY:Easy;\r\n#METER:3;\r\n"
        b"#NOTES:\r\n0000\r\n0000\r\n0000\r\n1001\r\n,\r\n0200\r\n0001\r\n030M\r\n0010\r\n,"
        b"\r\n1000\r\n0100\r\n0010\r\n0001\r\n;\r\n"
        b"#NOTEDATA:;\r\n#STEPSTYPE:pump-single;\r\n#DIFFICULTY:Hard;\r\n#METER:7;\r\n"
        b"#OFFSET:-0.2;\r\n#BPMS:0=140;\r\n#NOTES:\r\n10000\r\n00001\r\n01000\r\n00010\r\n,"
        b"\r\n00100\r\n00001\r\n01000\r\n00010\r\n;\r\n"
    )
    (folder / "Inactive.sm").write_bytes(
        b"#TITLE:Inactive;\r\n#MUSIC:missing.ogg;\r\n#OFFSET:-0.25;\r\n"
        b"#BPMS:0=120;\r\n#DELAYS:1=0.5;\r\n#STOPS:1=0.25;\r\n#WARPS:2=1;\r\n"
        b"#NOTES:dance-single:Silent:Easy:4:0,0,0,0,0:\r\n1000\r\n0100\r\n0001\r\n0010\r\n,"
        b"\r\n0001\r\n1000\r\n0100\r\n0010\r\n;\r\n"
        b"#NOTES:dance-single:Brackets:Hard:8:0,0,0,0,0:\r\n0000\r\n0000\r\n0000\r\n0000\r\n,"
        b"\r\n0101\r\n1101\r\n1000\r\n0000\r\n;\r\n"
        b"#NOTES:pump-double:Wide:Hard:10:0,0,0,0,0:\r\n0000000000\r\n,"
        b"\r\n1000000100\r\n0100100000\r\n0010010000\r\n0001001000\r\n;\r\n"
    )
    ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i"]
    subprocess.run([*ffmpeg, "sine=frequency=440:duration=6", folder / "test.mp3"], check=True)
    subprocess.run([*ffmpeg, "testsrc2=s=320x180:r=30:duration=10", "-c:v", "libx264",
                    folder / "demo.mp4"], check=True)
    subprocess.run([*ffmpeg, "testsrc2=s=240x160:r=25:duration=8", "-c:v", "mpeg4",
                    folder / "preview.avi"], check=True)
    shutil.copyfile(folder / "demo.mp4", folder / "mv-bg.mp4")
    for i in range(4854):
        item = game / ("Songs 2" if i % 2 else "Songs") / f"Pack {i%46:02d}" / f"Fixture {i:04d}"
        item.mkdir(parents=True)
        (item / "Example.sm").write_text(f"#TITLE:Fixture {i:04d};\n#ARTIST:Sample;\n#NOTES:0000;\n")
    # One chart with a known 80 ms delay. The music has a pulse every
    # half second from 0.50 s. The first step is scheduled for 0.58 s.
    fixture = game / "Songs" / "Pack 00" / "Fixture 0000"
    with wave.open(str(fixture / "beats.wav"), "wb") as audio:
        audio.setparams((1, 2, 24000, 0, "NONE", "NONE"))
        pulse = (b"\x00\x40" * 6 + b"\x00\xc0" * 6) * 20
        audio.writeframes(bytes(24000) + pulse.ljust(24000, b"\0") * 48)
    (fixture / "Example.sm").write_text(
        "#TITLE:Fixture 0000;\n#ARTIST:Sample;\n#MUSIC:beats.wav;\n#OFFSET:-0.58;\n#BPMS:0=120;\n"
        "#NOTES:dance-single:Sync:Medium:5:0,0,0,0,0:\n" + ",\n".join(["1001\n0100\n0010\n0001\n"] * 12) + ";")
    for i in (2, 4):
        dwi = game / "Songs" / f"Pack {i:02d}" / f"Fixture {i:04d}"
        (dwi / "Example.sm").unlink()
        (dwi / "Original.dwi").write_text(
            f"#TITLE:Fixture {i:04d};\n#ARTIST:Sample;\n#FILE:beats.wav;\n"
            "#GAP:250;\n#BPM:120;\n#SINGLE:BASIC:1:24682468;\n")
        shutil.copyfile(fixture / "beats.wav", dwi / "beats.wav")
        shutil.copyfile(folder / "demo.mp4", dwi / "Pack.mp4")
        if i == 4:
            shutil.copyfile(folder / "preview.avi", dwi / "Extra.avi")
    sma = game / "Songs" / "Pack 06" / "Fixture 0006"
    (sma / "Example.sm").unlink()
    (sma / "Original.sma").write_text(
        "#TITLE:Fixture 0006;\n#ARTIST:Sample;\n#MUSIC:beats.wav;\n"
        "#ROWSPERBEAT:0=192;\n#BPMS:0r=100;\n#ROWSPERBEAT:0=192;\n"
        "#OFFSET:-0.25;\n#BPMS:0r=120,768r=150;\n#TICKCOUNT:0r=2;\n"
        "#NOTES:pump-single::Medium:4:0,0,0,0,0:\n10000\n01000\n00100\n00010\n;\n")
    shutil.copyfile(fixture / "beats.wav", sma / "beats.wav")
    solo = game / "Songs" / "Pack 08" / "Fixture 0008"
    (solo / "Example.sm").unlink()
    (solo / "Original.sm").write_text(
        "#TITLE:Fixture 0008;\n#ARTIST:Sample;\n#MUSIC:beats.wav;\n#OFFSET:-0.25;\n#BPMS:0=120;\n"
        "#NOTES:dance-solo::Hard:14:0,0,0,0,0:\n000000\n111011\n000100\n000001\n;\n")
    shutil.copyfile(fixture / "beats.wav", solo / "beats.wav")
    # Left at beat 2 overlaps the Down hold by 125 ms. Right stays held.
    overlap = game / "Songs" / "Pack 10" / "Fixture 0010"
    (overlap / "Example.sm").write_text(
        "#TITLE:Fixture 0010;\n#ARTIST:Sample;\n#MUSIC:beats.wav;\n#OFFSET:-0.25;\n#BPMS:0=120;\n"
        "#NOTES:dance-single:Overlap:Hard:8:0,0,0,0,0:\n"
        "0202\n0000\n0000\n0000\n0000\n0000\n0000\n0000\n"
        "1000\n0300\n0000\n0000\n0000\n0000\n0000\n0003\n;\n")
    shutil.copyfile(fixture / "beats.wav", overlap / "beats.wav")
    early = game / "Songs" / "Pack 12" / "Fixture 0012"
    (early / "Example.sm").write_text(
        "#TITLE:Fixture 0012;\n#ARTIST:Sample;\n#MUSIC:beats.wav;\n#OFFSET:-0.221;\n#BPMS:0=126;\n"
        "#BGCHANGES:-0.483=Intro.mp4=1.000=1=0=0=StretchNoLoop==CrossFade==,\n"
        "12=Ending.png=1.000=1=0=0=Stretch==CrossFade==,\n"
        "99999=-nosongbg-=1.000=0=0=0 // preserve\n;\n"
        "#NOTES:dance-single:Intro:Easy:1:0,0,0,0,0:\n1000\n0100\n0010\n0001\n;\n")
    shutil.copyfile(fixture / "beats.wav", early / "beats.wav")
    shutil.copyfile(folder / "demo.mp4", early / "Intro.mp4")
    centered = game / "Songs" / "Pack 14" / "Fixture 0014"
    (centered / "Example.sm").write_text(
        "#TITLE:Fixture 0014;\n#ARTIST:Sample;\n#MUSIC:beats.wav;\n#BPMS:0=120;\n"
        "#BGCHANGES:0.000=Scene.avi=1.000=0=0=1=Centered====,\n"
        "99999=-nosongbg-=1.000=0=0=0 // preserve\n;\n#NOTES:0000;\n")
    shutil.copyfile(fixture / "beats.wav", centered / "beats.wav")
    shutil.copyfile(folder / "preview.avi", centered / "Scene.avi")
    repeated = game / "Songs" / "Pack 16" / "Fixture 0016"
    (repeated / "Movie.sma").write_text(
        "#TITLE:Fixture 0016;#ARTIST:Sample;#MUSIC:beats.wav;\n"
        "#ROWSPERBEAT:0=192;#OFFSET:-0.25;#BPMS:0r=120;\n"
        "#BGCHANGES:0r=Scene.mp4=1=0=0=1=UpperLeft====,4=black.png,8=Scene.mp4=1=1=0=0;\n"
        "#NOTES:pump-single::Easy:1:0,0,0,0,0:\n10000\n01000\n00100\n00001\n;\n")
    shutil.copyfile(fixture / "beats.wav", repeated / "beats.wav")
    shutil.copyfile(folder / "demo.mp4", repeated / "Scene.mp4")
    return folder


def snapshot(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}


def warm_start(manager, game, cache):
    # A song removed between launches should disappear after the check. Keep
    # the scan pending until Chrome has opened a real song from the saved list.
    cache.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=game / "Songs" / "Dance pack") as old:
        (Path(old) / "Old.sm").write_text("#TITLE:Retired song;\n#NOTES:0000;\n")
        seed = manager.Catalog(game, cache)
        seed.scan()
        assert len(seed.items) == 4856 and not seed.info["errors"]

    opened = threading.Event()

    class SlowCatalog(manager.Catalog):
        def scan(self):
            if not opened.wait(30):
                raise TimeoutError("Could not open an editor from the saved library")
            super().scan()

    class TrialManager(manager.Manager):
        def command(self, action, data):
            if action == "detail":
                opened.set()
            return super().command(action, data)

    with mock.patch.object(manager, "Catalog", SlowCatalog):
        return TrialManager(game, cache, readonly=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="also try a live yt-dlp search and short download")
    parser.add_argument("--source", action="store_true", help="test the checkout without building a ZIP")
    args = parser.parse_args()
    browser = shutil.which("google-chrome") or shutil.which("chromium")
    if not browser or not shutil.which("node"):
        parser.error("The browser check needs Chrome or Chromium and Node.js.")
    with TemporaryDirectory() as tmp:
        game = Path(tmp) / "Trial Game"
        if args.source:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        else:
            with ZipFile(build()) as archive:
                archive.extractall(game)
            sys.path.insert(0, str(game / "VideoManager"))
        import manager

        folder = fixtures(game)
        original = snapshot(folder)
        app = warm_start(manager, game, Path(tmp) / "cache")
        with manager.serve(app) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                subprocess.run(["node", Path(__file__).resolve().with_suffix(".cjs"),
                                browser, server.origin + server.prefix, folder / "preview.avi",
                                "online" if args.online else "offline"],
                               cwd=tmp, check=True, timeout=160)
            finally:
                server.shutdown()
                thread.join()
        if snapshot(folder) != original:
            raise RuntimeError("Undo did not restore the original song folder.")
        print("Browser checks passed. Original file hashes match.")


if __name__ == "__main__":
    main()

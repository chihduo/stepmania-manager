"""Run the real launcher and Chrome with pre-staged local releases, without network or a build."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from updates import runtime_files

# Override only the release source, inside the disposable app copies. Extraction
# and GitHub metadata validation have separate offline tests in test_updates.py.
FEED = """
def latest(current):
    log = Path(__file__).parent / "checks"
    with log.open("a") as out:
        out.write(current + "\\n")
    return {"1.0.0":("1.1.0",), "1.1.0":("1.2.0",), "1.2.0":("1.3.0",)}[current]

def stage(root, version):
    validate(root / "versions" / version, version)
    # Simulate adding a pack externally after the initial scan. Compatible
    # updates must keep the one-song snapshot until a manual rescan.
    if version == "1.1.0":
        extra = root.parent / "Songs 2/New Pack/Extra/Extra.sm"
        extra.parent.mkdir(parents=True)
        extra.write_text("#TITLE:Extra;\\n#NOTES:0000;")
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        game = Path(tmp) / "Game with spaces"
        song = game / "Songs/Test/Example/Test.sm"
        song.parent.mkdir(parents=True)
        song.write_text("#TITLE:Example;\n#NOTES:0000;")
        original = song.read_bytes()
        base = game / "VideoManager"
        script = "Start-Video-Manager.sh"
        for version in ("1.0.0", "1.1.0", "1.2.0", "1.3.0"):
            folder = base if version == "1.0.0" else base / "versions" / version
            for name in (*runtime_files(ROOT), script):
                target = folder / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, target)
            (folder / "release.json").write_text(json.dumps(dict(version=version, launcher=1)))
            with (folder / "updates.py").open("a") as out:
                out.write(FEED)
            with (folder / "web/app.js").open("a") as out:
                out.write(f'\nwindow.testBuild = "{version}";\n')
            if version == "1.3.0":
                (folder / "manager.py").write_text('raise SystemExit("Intentional startup failure")')

        # Both Bash entry points must follow current.json even from a different
        # working directory and an older downloaded copy of the script.
        launches = (
            (game, [sys.executable, "-B", base / "launcher.py"]),
            (game, [sys.executable, "-B", base / "manager.py"]),
            (tmp, ["bash", base / script]),
            (tmp, ["bash", base / "versions/1.1.0" / script]),
        )
        for attempt, (cwd, command) in enumerate(launches):
            process = subprocess.Popen([*command, "--cache", Path(tmp) / "cache", "--no-browser"],
                                       cwd=cwd, stdout=subprocess.PIPE, text=True)
            try:
                for line in process.stdout:
                    if line.startswith("Open  "):
                        url = line.split()[1]
                        break
                else:
                    raise RuntimeError("The launcher failed to start.")
                if not attempt:
                    browser = shutil.which("google-chrome") or shutil.which("chromium")
                    subprocess.run(["node", ROOT / "tools/browser_smoke.cjs", browser, url, "", "updates"],
                                   cwd=tmp, timeout=90, check=True)
                else:
                    with urllib.request.urlopen(url + "library", timeout=10) as response:
                        assert json.load(response)["release"]["current"] == "1.2.0"
                assert json.loads((base / "current.json").read_text()) == {"current":"1.2.0", "previous":"1.1.0"}
                assert sorted(p.read_text().strip() for p in base.rglob("checks")) == ["1.0.0", "1.1.0", "1.2.0"]
                assert song.read_bytes() == original
            finally:
                process.send_signal(2)
                process.wait(timeout=10)
    print("Manual update checks, snapshot reuse, manual rescan, rollback, restart and song preservation passed.")


if __name__ == "__main__":
    main()

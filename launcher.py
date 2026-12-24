"""Keep one private loopback socket while switching between manager releases on WSL."""
import argparse
import json
import os
from pathlib import Path
import secrets
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import webbrowser

from catalog import digest
from updates import number, validate, version_at

ROOT = Path(__file__).resolve().parent


def folder(version):
    number(version)
    if version == version_at(ROOT):
        return ROOT
    path = ROOT / "versions" / version
    if path.resolve() != path:
        raise ValueError("The installed release must not be a link.")
    validate(path, version)
    return path


def installed(root=None):
    root = ROOT if root is None else root
    base = version_at(root)
    state = root / "current.json"
    if state.is_file():
        try:
            data = json.loads(state.read_text(encoding="utf-8"))
            if number(data["current"]) > number(base):
                previous = data.get("previous", base)
                if not number(base) <= number(previous) < number(data["current"]):
                    previous = base
                return data["current"], previous
        except (ValueError, TypeError, KeyError):
            print("Cannot read current.json. Using the bundled version.", file=sys.stderr)
    return base, None


def is_update(config):
    """Distinguish a live upgrade from a normal start or a rollback."""
    if config["readonly"] or config["notice"]:
        return False
    if "switching" in config:
        return config["switching"] is True
    # An in-app update keeps the original launcher. Older launchers commit
    # current.json only after the new worker reports ready, so it still names
    # the outgoing release here (or the bundled version on the first switch).
    try:
        current, _ = installed(Path(config["root"]))
        return number(config["version"]) > number(current)
    except (OSError, ValueError):
        return False


def remember(current, previous):
    with tempfile.NamedTemporaryFile(mode="w", dir=ROOT, delete=False) as file:
        json.dump({"current": current, "previous": previous or version_at(ROOT)}, file)
    try:
        os.replace(file.name, ROOT / "current.json")
    finally:
        Path(file.name).unlink(missing_ok=True)


def start(listener, config, version, notice):
    # Use a fresh interpreter for every version. Session secrets stay off the command line.
    process = subprocess.Popen(
        [sys.executable, "-B", "-c", "import manager; manager.worker()"],
        cwd=folder(version), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        text=True, pass_fds=(listener.fileno(),))
    try:
        print(json.dumps(dict(config, version=version, notice=notice, fd=listener.fileno())),
              file=process.stdin, flush=True)
        if not select.select([process.stdout], [], [], 20)[0] or process.stdout.readline() != "ready\n":
            raise RuntimeError(f"Manager {version} failed its startup check.")
        return process
    except BaseException:
        stop(process)
        raise


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    process.stdin.close()
    process.stdout.close()


def supervise(listener, config, show):
    current, previous = installed()
    base = version_at(ROOT)
    notice = ""
    first = True
    switching = False
    while True:
        process = None
        try:
            try:
                process = start(listener, dict(config, switching=switching), current, notice)
                if switching:
                    remember(current, previous)
            except (OSError, ValueError, RuntimeError) as exc:
                if process:
                    stop(process)
                if current == base:
                    raise
                print(f"Cannot start {current}. {exc}", file=sys.stderr)
                failed, current = current, previous or base
                previous = base if current != base else None
                notice = f"Version {failed} could not start. Restored version {current}."
                # A failed handoff never replaced the previous pointer. Repair a
                # broken installation discovered on a later launch if possible.
                if not switching and not config["readonly"]:
                    try:
                        remember(current, previous)
                    except OSError as error:
                        print(error, file=sys.stderr)
                switching = False
                continue
            print("serve", file=process.stdin, flush=True)
            if first:
                show()
                first = False
            print(f"Running manager {current}", flush=True)
            if process.wait() != 0:
                raise RuntimeError("Manager stopped unexpectedly. Restart the launcher.")
            target = process.stdout.readline().strip()
            if not target:
                return
            if config["readonly"] or number(target) <= number(current):
                raise ValueError("Unexpected update request.")
            previous, current = current, target
            switching, notice = True, ""
        finally:
            if process:
                stop(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=Path.cwd(), help="Folder with Songs and/or Songs 2")
    parser.add_argument("--cache", type=Path, help="Local scratch directory")
    parser.add_argument("--read-only", action="store_true", help="Disable saving, installation and undo")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            parser.error(tool + " is required. Install ffmpeg in WSL first.")
    game = args.game.expanduser().resolve()
    cache = args.cache or Path.home() / ".cache" / "stepmania-video" / digest(game)[:16]
    config = dict(game=str(game), cache=str(cache.expanduser().resolve()), readonly=args.read_only,
                  prefix="/" + secrets.token_urlsafe(24) + "/", root=str(ROOT))

    def show():
        url = f"http://127.0.0.1:{listener.getsockname()[1]}" + config["prefix"]
        print(f"Game folder  {game}\nCache  {cache}\nOpen  {url}\nPress Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            if shutil.which("cmd.exe"):
                subprocess.Popen(["cmd.exe", "/d", "/c", "start", "", url])
            else:
                webbrowser.open(url)

    try:
        with socket.create_server(("127.0.0.1", args.port)) as listener:
            supervise(listener, config, show)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

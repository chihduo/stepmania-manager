"""Manual GitHub release checks and verified, side-by-side installations."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile

# WSL runs on Linux, but package entries must be safe on the Windows drive.
try:
    from ntpath import isreserved
except ImportError:  # Python 3.10–3.12
    from pathlib import PureWindowsPath

    def isreserved(name):
        return PureWindowsPath(name).is_reserved()

REPO = "chihduo/stepmania-manager"
ASSET = "StepMania-Video-Manager.zip"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
MAX_DOWNLOAD = 64 * 1024**2
MAX_EXPANDED = 192 * 1024**2
PROTOCOL = 1
CORE = (
    "release.json", "launcher.py", "updates.py",
    "catalog.py", "chartedit.py", "install.py", "legacy.py", "manager.py", "media.py", "noteskin.py", "steps.py",
    "web/chart-editor.js", "web/noteskin.js", "web/update.js", "web/app.css", "web/app.js", "web/index.html",
    "web/clap.ogg", "web/preview.js", "web/field.js", "web/stage.js", "web/timing.js",
    "web/dance-worker.js", "web/sync-worker.js", "web/footnotes/dancer.js",
    "web/smeditor/FILES.txt", "web/smeditor/app/index.html",
)


def number(version):
    if not isinstance(version, str) or not re.fullmatch(r"(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}", version, re.ASCII):
        raise ValueError("Invalid release version. Expected a stable version such as 1.2.3.")
    return tuple(map(int, version.split(".")))


def version_at(folder):
    try:
        info = json.loads((folder / "release.json").read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("The manager's release.json is not valid JSON.") from exc
    if not isinstance(info, dict) or info.get("launcher") != PROTOCOL:
        raise ValueError("This release requires a different launcher. Install the full manager package.")
    number(info.get("version"))
    return info["version"]


def runtime_files(folder):
    assets = (folder / "web/smeditor/FILES.txt").read_text(encoding="utf-8").splitlines()
    if "app/index.html" not in assets:
        raise ValueError("Incomplete SMEditor file list.")
    return (*CORE, *("web/smeditor/" + name for name in assets if name != "app/index.html"))


def validate(folder, expected):
    if version_at(folder) != expected:
        raise ValueError("Package version does not match the release.")
    for name in runtime_files(folder):
        check_path(name)
        path = folder / name
        if not path.is_file() or path.resolve() != path or not path.stat().st_size:
            raise ValueError(f"Missing or unsafe manager file: {name}")


def check_path(name):
    for part in name.split("/"):
        if (not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_. -]*", part) or
                part.endswith((" ", ".")) or isreserved(part)):
            raise ValueError("Unsafe path in the manager package.")


class GitHubRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if target.scheme != "https" or target.hostname not in (
                "api.github.com", "github.com", "release-assets.githubusercontent.com",
                "objects.githubusercontent.com", "github-releases.githubusercontent.com"):
            raise ValueError("Unexpected GitHub download location.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "StepMania-Video-Manager"})
    return urllib.request.build_opener(GitHubRedirects).open(request, timeout=20)


def latest(current):
    with fetch(LATEST) as response:
        raw = response.read(1024**2 + 1)
    if len(raw) > 1024**2:
        raise ValueError("GitHub release information is too large.")
    try:
        release = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("GitHub did not return valid release JSON. Check your connection and retry.") from exc
    if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
        raise ValueError("The release is not a published stable version.")
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("The release tag must start with v.")
    version = tag[1:]
    if number(version) <= number(current):
        return None
    assets = release.get("assets")
    if not isinstance(assets, list) or not all(isinstance(a, dict) for a in assets):
        raise ValueError("GitHub returned an invalid list of release assets. Try again later.")
    assets = [a for a in assets if a.get("name") == ASSET and a.get("state") == "uploaded"]
    if len(assets) != 1:
        raise ValueError("The release has no unique manager download. Try again later.")
    size, digest = assets[0].get("size"), assets[0].get("digest")
    if type(size) is not int or not 0 < size <= MAX_DOWNLOAD:
        raise ValueError("Unexpected manager download size.")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("GitHub did not provide a SHA-256 digest. Update skipped.")
    return version, size, digest[7:]


def download(file, version, size, expected):
    # Never accept a URL, a version or a checksum from the browser.
    url = f"https://github.com/{REPO}/releases/download/v{version}/{ASSET}"
    digest = hashlib.sha256()
    with fetch(url) as response, file.open("xb") as out:
        while chunk := response.read(256 * 1024):
            size -= len(chunk)
            if size < 0:
                raise ValueError("Manager download exceeded the published size.")
            digest.update(chunk)
            out.write(chunk)
    if size or digest.hexdigest() != expected:
        raise ValueError("Incomplete download or SHA-256 mismatch. Update skipped.")


def unpack(file, folder):
    with zipfile.ZipFile(file) as archive:
        entries = archive.infolist()
        if len(entries) > 2048 or sum(item.file_size for item in entries) > MAX_EXPANDED:
            raise ValueError("Manager package exceeds extraction limits.")
        seen = set()
        for item in entries:
            name = item.filename
            kind = stat.S_IFMT(item.external_attr >> 16)
            if (not name.startswith("VideoManager/") or item.orig_filename != name or
                    name.casefold() in seen or kind not in (0, stat.S_IFREG) or item.is_dir()):
                raise ValueError("Unexpected or duplicate manager package entry.")
            seen.add(name.casefold())
            relative = name[len("VideoManager/"):]
            check_path(relative)
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as src, target.open("xb") as dest:
                shutil.copyfileobj(src, dest)


def stage(root, version, size, digest):
    number(version)
    versions = root / "versions"
    if versions.is_symlink():
        raise ValueError("The versions folder cannot be a link.")
    versions.mkdir(mode=0o700, exist_ok=True)
    target = versions / version
    with tempfile.TemporaryDirectory(dir=versions, prefix=".download-") as tmp:
        file = Path(tmp) / "package.zip"
        folder = Path(tmp) / "app"
        download(file, version, size, digest)
        unpack(file, folder)
        validate(folder, version)
        if target.is_symlink():
            raise ValueError("The update destination cannot be a link.")
        if target.exists():
            # A previous session may have downloaded this release already.
            def contents(path):
                result = {}
                for f in path.rglob("*"):
                    if f.is_symlink():
                        raise ValueError("Unexpected link in the staged release.")
                    if f.is_file():
                        result[f.relative_to(path)] = hashlib.sha256(f.read_bytes()).digest()
                return result
            if contents(target) != contents(folder):
                raise ValueError(f"The existing folder for {version} differs from the verified release.")
        else:
            folder.rename(target)


class Updates:
    """The server only checks GitHub in response to an explicit check-update POST."""

    def __init__(self, root, current, readonly):
        self.root, self.current, self.readonly = root, current, readonly
        self.pending = self.switch_to = None
        self.check_lock = threading.Lock()

    def check(self):
        if not self.check_lock.acquire(blocking=False):
            raise ValueError("An update check is already running.")
        try:
            if self.pending:
                return {"ready": self.pending}
            release = latest(self.current)
            if not release:
                return {"message": f"Version {self.current} is up to date."}
            version = release[0]
            if self.readonly:
                return {"message": f"Version {version} is available. Restart without --read-only to update."}
            stage(self.root, *release)
            self.pending = version
            return {"ready": version}
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise ValueError("No public release found. Keep using the current version.") from exc
            if exc.code in (403, 429):
                raise ValueError("GitHub is limiting requests. Try again later.") from exc
            raise ValueError(f"GitHub returned HTTP {exc.code}. Try again later.") from exc
        except urllib.error.URLError as exc:
            raise ValueError("Cannot reach GitHub. Check your connection and try again.") from exc
        except zipfile.BadZipFile as exc:
            raise ValueError("Cannot read the downloaded manager ZIP. Update skipped.") from exc
        finally:
            self.check_lock.release()

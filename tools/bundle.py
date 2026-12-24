"""Build the portable Windows / WSL folder without including a checkout or user media."""
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import updates

OUTPUT = ROOT / "dist" / "StepMania-Video-Manager.zip"
FILES = (
    "README.md", "Start-Video-Manager.cmd", "Start-Video-Manager.sh",
    *updates.runtime_files(ROOT),
    "web/footnotes/Footnotes-LICENSE.txt", "web/footnotes/Three-LICENSE.txt",
    "web/footnotes/StepMania-LICENSE.txt", "web/Assistant-OFL.txt",
    "tests/test_manager.py", "tests/test_cache.py", "tests/test_steps.py", "tests/test_chartedit.py",
    "tests/test_legacy.py", "tests/test_updates.py",
)


def build():
    updates.validate(ROOT, updates.version_at(ROOT))
    OUTPUT.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as temp:
        path = Path(temp.name)
    try:
        with ZipFile(path, "w", ZIP_DEFLATED, compresslevel=9) as archive:
            for name in FILES:
                if name.endswith(".sh"):
                    # Keep the executable bit for users who extract with unzip in WSL.
                    archive.write(ROOT / name, "VideoManager/" + name)
                    continue
                data = (ROOT / name).read_bytes()
                if name == "README.md":
                    # Only the checkout has developer tools and the original design documents.
                    data = data.partition(b"\n## Develop and package\n")[0].rstrip() + b"\n"
                if name.endswith(".cmd"):
                    data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                archive.writestr("VideoManager/" + name, data)
        with ZipFile(path) as archive:
            bad = archive.testzip()
            if bad:
                raise ValueError(f"ZIP verification failed for {bad}")
        path.replace(OUTPUT)
    finally:
        path.unlink(missing_ok=True)
    return OUTPUT


if __name__ == "__main__":
    print(build())

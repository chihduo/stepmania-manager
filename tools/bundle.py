"""Build the portable Windows / WSL folder without including a checkout or user media."""
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "dist" / "StepMania-Video-Manager.zip"
FILES = (
    "README.md", "Start-Video-Manager.cmd",
    "catalog.py", "install.py", "manager.py", "media.py", "steps.py",
    "web/app.css", "web/app.js", "web/index.html", "web/clap.ogg",
    "web/preview.js", "web/field.js", "web/stage.js", "web/timing.js", "web/dance-worker.js",
    "web/sync-worker.js",
    "web/footnotes/dancer.js", "web/footnotes/Footnotes-LICENSE.txt",
    "web/footnotes/Three-LICENSE.txt", "web/footnotes/StepMania-LICENSE.txt",
    "tests/test_manager.py", "tests/test_steps.py",
)


def build():
    OUTPUT.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=OUTPUT.parent, delete=False) as temp:
        path = Path(temp.name)
    try:
        with ZipFile(path, "w", ZIP_DEFLATED, compresslevel=9) as archive:
            for name in FILES:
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

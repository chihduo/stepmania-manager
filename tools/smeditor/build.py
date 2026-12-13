"""Rebuild the offline SMEditor runtime from a clean, pinned upstream checkout."""
from pathlib import Path
import gzip
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

REVISION = "bff17f0839109acd5dbcbe6f2febca7002f3f20c"
OUT = Path(__file__).resolve().parents[2] / "web" / "smeditor"


def change(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError(f"Unexpected upstream source in {path}: {old}")
    path.write_text(text.replace(old, new))


def adapt(root):
    app = root / "app"
    # Compile only the editor. No landing page, telemetry, updater, web manifest
    # or service worker. Relative asset URLs respect the local session prefix.
    (app / "index.html").write_text("""<!doctype html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="./index.css"><title>SMEditor</title></head>
<body><div id="app"></div><script type="module" src="./src/App.tsx"></script></body></html>""")
    (root / "vite.config.js").write_text("""
import react from "@vitejs/plugin-react"
import dynamicImports from "@rollup/plugin-dynamic-import-vars"
export default {
  base: "./", plugins: [react()],
  build: {target: "esnext", license: {fileName:"DEPENDENCIES.txt"}, rollupOptions: {input: "app/index.html",
    plugins: [dynamicImports({warnOnError:true})]}}
}
""")
    for file in [app / "index.css", app / "src/gui/Icons.tsx", app / "src/gui/window/About/AboutWindow.tsx"]:
        file.write_text(file.read_text().replace("/smeditor/assets/", "../assets/"))
    src = app / "src"
    entry = src / "App.tsx"
    change(entry, 'import { registerSW } from "virtual:pwa-register"', '')
    change(entry, 'this.checkCoreVersion()', '')
    change(entry, 'const update = registerSW({})', 'const update = () => {}')
    change(entry, '    loadFlags()', '''    Flags.url = new URL("input.ssc", location.href).href
    Flags.hidePoweredByText = true''')
    # loadSM has already selected the only chart in our temporary file.
    text = entry.read_text()
    start = text.index("        this.chartManager.loadSM(Flags.url)")
    end = text.index("      WindowManager.openWindow(InitialWindow())", start)
    entry.write_text(text[:start] + """        this.chartManager.loadSM(Flags.url).then(
          () => window.frameElement?.editorReady(this),
          error => window.frameElement?.editorError(String(error))
        )
        return
      }
""" + text[end:])
    change(entry, 'window.addEventListener("drop", event => {',
           '''window.addEventListener("drop", event => {
      if (window.frameElement) { event.preventDefault(); return }''')
    # The manager preserves the timing scope of each original field.
    # Omit the split-timing picker from this single-chart view.
    timing = src / "gui/element/status/TimingContainer.tsx"
    source = timing.read_text()
    start = source.rindex("      <button", 0, source.index("Manage split timing"))
    end = source.index("      </button>", start) + len("      </button>")
    timing.write_text(source[:start] + source[end:])
    # No URL-based fetches for simfile references. The manager supplies a
    # virtual directory with exactly one chart and its optional local audio.
    handler = src / "util/file-handler/URLFileHandler.ts"
    handler.write_text(Path(__file__).with_name("SongFiles.ts").read_text())
    menu = src / "data/MenubarData.ts"
    menu.write_text(menu.read_text() + """
MENUBAR_DATA.file.options = [{ type:"selection", id:"save" }]
MENUBAR_DATA.chart.options = [{ type:"selection", id:"timingDataRow" }]
delete MENUBAR_DATA.scripts
delete MENUBAR_DATA.help
""")
    keys = src / "data/KeybindData.ts"
    keys.write_text(keys.read_text() + """
for (const id of ["newSong", "openSong", "newWindow", "previousSong", "nextSong",
  "openChart", "songProperties", "export", "editCustomScripts"]) {
  KEYBIND_DATA[id].disabled = () => true
}
KEYBIND_DATA.save.disabled = () => !window.frameElement?.requestSave
KEYBIND_DATA.save.callback = () => window.frameElement?.requestSave?.()
""")


def build(source):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if head != REVISION:
        raise ValueError("Expected tillvit/smeditor " + REVISION)
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", "app", "public", "LICENSE"], cwd=source, check=True)
    with TemporaryDirectory(dir=source) as tmp:
        root = Path(tmp)
        shutil.copytree(source / "app", root / "app")
        for name in ["font", "svg"]:
            shutil.copytree(source / "public/assets" / name, root / "public/assets" / name)
        (root / "public/assets/icon").mkdir()
        shutil.copyfile(source / "public/assets/icon/logo.png", root / "public/assets/icon/logo.png")
        adapt(root)
        subprocess.run([source / "node_modules/.bin/vite", "build"], cwd=root, check=True)
        dist = root / "dist"
        # Vite's output only. Keep unminified integration code here in tools.
        for file in dist.rglob("*"):
            if file.suffix in (".js", ".css"):
                file.with_suffix(file.suffix + ".gz").write_bytes(gzip.compress(file.read_bytes(), mtime=0))
                file.unlink()
        shutil.copyfile(source / "LICENSE", dist / "SMEditor-LICENSE.txt")
        (dist / "VERSION.txt").write_text(f"https://github.com/tillvit/smeditor/tree/{REVISION}\n")
        credits = set()
        for path in (root / "app/src/chart/gameTypes/noteskin").rglob("Noteskin.ts"):
            for line in path.read_text().splitlines():
                if line.startswith("// ") and "https://" in line:
                    credits.add(line[3:])
        (dist / "NOTESKINS.txt").write_text("\n".join(sorted(credits)) + "\n")
        for notice in [*dist.glob("*.txt"), *dist.rglob("*.svg")]:
            notice.write_text("\n".join(line.rstrip() for line in notice.read_text().splitlines()).strip() + "\n")
        # Remove only files in the previous build's manifest.
        manifest = OUT / "FILES.txt"
        if manifest.exists():
            for item in manifest.read_text().splitlines():
                target = OUT / item
                if target.resolve().is_relative_to(OUT.resolve()):
                    target.unlink(missing_ok=True)
        shutil.copytree(dist, OUT, dirs_exist_ok=True)
        manifest.write_text("".join(path.relative_to(dist).as_posix() + "\n"
                                    for path in sorted(dist.rglob("*")) if path.is_file()))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())

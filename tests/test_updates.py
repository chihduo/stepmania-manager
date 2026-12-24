"""Offline tests. No installer is built or published by this suite."""
import hashlib
import io
import json
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile

import launcher
import manager
import updates


def fixture(version="1.2.0", extra=None):
    """A miniature file tree with inert file contents for the extractor."""
    entries = {name: b"fixture" for name in updates.CORE}
    entries["release.json"] = json.dumps(dict(version=version, launcher=1))
    entries["web/smeditor/FILES.txt"] = "app/index.html\n"
    entries.update(extra or {})
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for file, content in entries.items():
            z.writestr("VideoManager/" + file, content)
    return data.getvalue()


def metadata(data, **fields):
    asset = dict(name=updates.ASSET, state="uploaded", size=len(data),
                 digest="sha256:" + hashlib.sha256(data).hexdigest())
    return json.dumps(dict(dict(tag_name="v1.2.0", draft=False, prerelease=False, assets=[asset]),
                           **fields)).encode()


class ManualUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.app = updates.Updates(self.root, "1.1.0", False)
        self.fetch = self.enter_mock()
        self.version = self.root / "versions/1.2.0"

    def enter_mock(self):
        patch = mock.patch.object(updates, "fetch")
        self.addCleanup(patch.stop)
        return patch.start()

    def responses(self, *bodies):
        self.fetch.side_effect = [io.BytesIO(body) for body in bodies]

    def test_check_downloads_once_but_does_not_activate(self):
        data = fixture()
        self.responses(metadata(data), data)
        self.assertEqual(self.app.check(), {"ready": "1.2.0"})
        self.assertIsNone(self.app.switch_to)
        self.assertFalse((self.root / "current.json").exists())
        self.assertEqual(updates.version_at(self.version), "1.2.0")
        self.assertEqual(self.app.check(), {"ready": "1.2.0"})
        self.assertEqual(self.fetch.call_count, 2)
        self.assertEqual(self.fetch.call_args_list[0].args[0], updates.LATEST)
        self.assertTrue(self.fetch.call_args.args[0].endswith("/v1.2.0/" + updates.ASSET))

    def test_order_stability_and_read_only(self):
        self.assertGreater(updates.number("1.10.0"), updates.number("1.9.99"))
        self.responses(metadata(b"x", tag_name="v1.0.9"), metadata(b"x"))
        self.assertIn("up to date", self.app.check()["message"])
        self.app.readonly = True
        self.assertIn("read-only", self.app.check()["message"])
        self.assertFalse(self.version.exists())
        for fields in (dict(draft=True), dict(prerelease=True), dict(tag_name="v2.0.0-beta"),
                       dict(tag_name="../bad"), dict(assets=[]),
                       dict(assets=[dict(name=updates.ASSET, state="uploaded", size=42)])):
            self.responses(metadata(b"x", **fields))
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.app.check()

    def test_windows_device_names_are_rejected_on_every_python(self):
        updates.check_path("web/icon/console.png")
        for name in ("NUL", "con.txt", "web/Aux .txt", "web/Lpt9.png", "COM1.js"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unsafe path"):
                updates.check_path(name)

    def test_distinguish_release_response_from_bad_download(self):
        invalid_manifest = fixture(extra={"release.json": "{"})
        for bodies, error in (
                ((b"<html>not JSON</html>",), "GitHub.*JSON"),
                ((metadata(b"x", assets=None),), "GitHub.*assets"),
                ((metadata(b"x", assets=[None]),), "GitHub.*assets"),
                ((metadata(b"x"), b"x"), "ZIP"),
                ((metadata(invalid_manifest), invalid_manifest), "release.json")):
            with self.subTest(error=error):
                self.responses(*bodies)
                with self.assertRaisesRegex(ValueError, error):
                    self.app.check()
                self.assertIsNone(self.app.pending)
                self.assertFalse(self.version.exists())
        data = fixture()
        self.responses(metadata(data), data)
        self.assertEqual(self.app.check(), {"ready": "1.2.0"})

    def test_corrupt_and_oversized_downloads(self):
        data = fixture()
        for value in (data[:-1], data + b"x", data[:-1] + b"x"):
            self.responses(metadata(data), value)
            with self.assertRaises(ValueError):
                self.app.check()
        with mock.patch.object(updates, "MAX_DOWNLOAD", 12):
            self.responses(metadata(data))
            with self.assertRaises(ValueError):
                self.app.check()
        self.assertFalse(self.version.exists())
        self.assertIsNone(self.app.pending)

    def test_bad_layout_and_traversal(self):
        for data in (fixture("1.3.0"), fixture(extra={"../evil": b"x"}),
                     fixture(extra={"web/../../evil": b"x"}), fixture(extra={"WEB/App.js": b"x"}),
                     fixture(extra={"web/x:stream": b"x"}), fixture(extra={"web\\..\\file": b"x"}),
                     fixture(extra={"con.txt": b"x"}), fixture(extra={"manager.py": b""}),
                     fixture(extra={"web/smeditor/FILES.txt": b"../evil\n"}), b"not an archive"):
            self.responses(metadata(data), data)
            with self.assertRaises(ValueError):
                self.app.check()
        self.assertFalse(list((self.root / "versions").iterdir()))
        self.assertIsNone(self.app.pending)

    def test_symlinks_rejected(self):
        dest = self.root / "other"
        dest.mkdir()
        (self.root / "versions").symlink_to(dest)
        data = fixture()
        self.responses(metadata(data), data)
        with self.assertRaisesRegex(ValueError, "link"):
            self.app.check()
        self.assertFalse(list(dest.iterdir()))
        link = zipfile.ZipInfo("VideoManager/manager.py")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr(link, "../../x")
        with self.assertRaises(ValueError):
            updates.unpack(stream, dest)

    def test_offline_and_no_public_releases(self):
        for err in (urllib.error.URLError("offline"), urllib.error.HTTPError("", 404, "", {}, None)):
            self.fetch.side_effect = err
            with self.assertRaises(ValueError):
                self.app.check()
            self.assertIsNone(self.app.pending)
            self.assertFalse(self.version.exists())

    def test_only_authenticated_manual_post_checks_and_busy_switch_is_declined(self):
        (self.root / "Songs").mkdir()
        app = manager.Manager(self.root, self.root / "cache", False)
        with app.scan_lock:
            pass
        server = manager.serve(app, updater=self.app)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = server.origin + server.prefix
        for page in ("", "app.js", "library", ""):
            with urllib.request.urlopen(base + page) as response:
                self.assertEqual(response.status, 200)
        for req in (base + "check-update", urllib.request.Request(base + "check-update", b"{}"),
                    urllib.request.Request(base + "check-update", b"{}", {"X-Video-Manager":"1", "Origin":"https://example.com"})):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(req)
        self.fetch.assert_not_called()
        data = fixture()
        self.responses(metadata(data), data)
        def post(action, **payload):
            req = urllib.request.Request(base + action, json.dumps(payload).encode(), {"X-Video-Manager":"1"})
            with urllib.request.urlopen(req) as response:
                return json.load(response)
        self.assertEqual(post("check-update")["ready"], "1.2.0")
        with app.scan_lock, self.assertRaises(urllib.error.HTTPError):
            post("apply-update", version="1.2.0")
        with self.assertRaises(urllib.error.HTTPError):
            post("apply-update", version="1.3.0")
        self.assertIsNone(self.app.switch_to)

    def test_only_a_forward_switch_can_skip_the_folder_check(self):
        config = dict(root=str(self.root), version="1.2.0", notice="", readonly=False)
        self.assertTrue(launcher.is_update(dict(config, switching=True)))
        self.assertFalse(launcher.is_update(dict(config, switching=False)))
        self.assertFalse(launcher.is_update(dict(config, switching=True, notice="Restored")))
        self.assertFalse(launcher.is_update(dict(config, switching=True, readonly=True)))

    def test_switch_from_a_launcher_installed_before_the_scan_optimization(self):
        config = dict(root=str(self.root), version="1.0.0", notice="", readonly=False)
        (self.root / "release.json").write_text('{"version":"1.0.0","launcher":1}')
        self.assertFalse(launcher.is_update(config))
        config["version"] = "1.1.0"
        self.assertTrue(launcher.is_update(config))
        with mock.patch.object(launcher, "ROOT", self.root):
            launcher.remember("1.1.0", "1.0.0")
        self.assertFalse(launcher.is_update(config))
        config["version"] = "1.2.0"
        self.assertTrue(launcher.is_update(config))
        self.assertFalse(launcher.is_update(dict(config, notice="Restored")))
        (self.root / "release.json").unlink()
        self.assertFalse(launcher.is_update(config))

    def test_older_state_cannot_override_newer_bootstrap(self):
        (self.root / "release.json").write_text('{"version":"2.0.0","launcher":1}')
        with mock.patch.object(launcher, "ROOT", self.root):
            launcher.remember("1.5.0", "1.4.9")
            self.assertEqual(launcher.installed(), ("2.0.0", None))
            launcher.remember("2.2.0", "2.1.0")
            self.assertEqual(launcher.installed(), ("2.2.0", "2.1.0"))

import tempfile
from pathlib import Path
import unittest
from unittest import mock

import chartedit
import install
import manager


HEADER = (b"\xef\xbb\xbf#TITLE:Example;\r\n// original credit \x83\r\n#MUSIC:Track.OGG;\r\n#OFFSET:-0.25;\r\n"
          b"#BPMS:0=120,8=150;\r\n#BGCHANGES:0=demo.mp4=1=0=0=0;\r\n#BGCHANGES2:4=overlay.png;\r\n")
EASY = (b"#NOTEDATA:;\r\n#STEPSTYPE:dance-single;\r\n#DIFFICULTY:Easy;\r\n#METER:3;\r\n"
        b"#CREDIT:Keep me;\r\n#NOTES:\r\n1000\r\n0000\r\n0100\r\n0001\r\n;\r\n")
HARD = (b"// other chart\r\n#NOTEDATA:;\r\n#STEPSTYPE:pump-single;\r\n#DIFFICULTY:Hard;\r\n"
        b"#METER:7;\r\n#BPMS:0=140;\r\n#NOTES:\r\n01000\r\n10000\r\n00100\r\n00010\r\n;\r\n")
SM = (b"#NOTES:dance-single:My\\:Chart:Easy:3:0,0,0,0,0:\r\n1000\r\n0000\r\n0100\r\n0001\r\n;\r\n"
      b"#NOTES:dance-single:Other:Hard:8:0,0,0,0,0:\r\n0010\r\n0001\r\n0010\r\n0100\r\n;\r\n")
ROWS = "1000\n0000\n0100\n0001"
CHANGE = dict(baseline=ROWS, rows=ROWS.replace("0000", "0010"))


class Editing(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Songs 2" / "Pack" / "Song"
        self.folder.mkdir(parents=True)
        self.file = self.folder / "Game.ssc"
        self.file.write_bytes(HEADER + EASY + HARD)
        self.alt = self.folder / "Old.sm"
        self.alt.write_bytes(HEADER + SM)
        (self.folder / "Track.ogg").write_bytes(b"original audio")
        self.app = manager.Manager(self.root, self.root / "cache", False)
        with self.app.scan_lock:
            self.song = next(iter(self.app.catalog.items.values()))

    def open(self, key="0/0"):
        self.info = dict(song=self.song["id"], stamp=self.song["stamp"], key=key)
        doc = self.app.command("edit-open", self.info)
        self.info.update(hash=doc["hash"], confirm=True)
        return doc

    def save(self, changes, **more):
        result = self.app.command("edit-save", dict(self.info, changes=changes, **more))
        self.song = result["song"]
        return result["key"]

    def undo(self):
        result = self.app.command("edit-undo", self.info)
        self.song = result["song"]
        return result["key"]

    def test_song_scoped_roundtrip(self):
        doc = self.open()
        self.assertEqual(doc["source"].count("#NOTEDATA:"), 1)
        self.assertNotIn("BGCHANGES", doc["source"])
        self.assertIn("#MUSIC:audio.ogg", doc["source"])
        self.assertEqual(self.app.media.resolve(doc["audio"]), self.folder / "Track.ogg")
        before = self.file.read_bytes()
        self.assertEqual(self.save(CHANGE), "0/0")
        self.assertEqual(manager.Catalog(self.root, self.root / "cache").items[self.song["id"]], self.song)
        self.assertEqual(self.file.read_bytes(), before.replace(b"\r\n0000\r\n", b"\r\n0010\r\n"))
        self.assertIn("Easy", self.open()["undo"])
        self.undo()
        self.assertEqual(before, self.file.read_bytes())
        self.assertEqual(manager.Catalog(self.root, self.root / "cache").items[self.song["id"]], self.song)
        self.assertFalse(self.open()["undo"])

    def test_alias_and_wrong_difficulty(self):
        old = SM.replace(b"Easy", b"Basic")
        sheet = chartedit.Sheet(HEADER + old, 0, False)
        self.assertEqual(sheet.difficulty, "Easy")
        revised, _ = sheet.revise(CHANGE, False)
        self.assertIn(b":Basic:", revised)
        self.open()
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(CHANGE, key="0/1")

    def test_alternate_file_exports_a_full_ssc_without_changing_active_song(self):
        doc = self.open("1/0")
        self.assertTrue(doc["exportOnly"])
        with self.assertRaisesRegex(ValueError, "destination"):
            self.save(CHANGE)
        result = self.app.command("edit-save", dict(self.info, exportOnly=True, copy=True,
                                  changes=dict(CHANGE, meter="4", difficulty="Medium")))
        self.assertEqual(result["download"], "Old.ssc")
        saved = chartedit.Sheet(result["content"].encode(), 2, True)
        self.assertEqual(len(saved.sections), 3)
        self.assertEqual(saved.meta["DESCRIPTION"], "My:Chart")
        self.assertEqual((saved.difficulty, saved.meter), ("Medium", "4"))
        self.assertEqual(saved.rows, CHANGE["rows"])
        self.assertEqual(self.file.read_bytes(), HEADER + EASY + HARD)
        self.assertEqual(self.alt.read_bytes(), HEADER + SM)
        self.assertFalse(self.alt.with_suffix(".ssc").exists())
        self.assertIsNone(install.latest(self.app.catalog, self.song)[0])

    def test_timing_scopes(self):
        self.open("0/1")
        self.save(dict(timing={"OFFSET":"0", "BPMS":"0=130", "STOPS":"2=0.25"}))
        body = self.file.read_bytes()
        self.assertTrue(body.startswith(HEADER + EASY))
        self.assertIn(b"#BPMS:0=130;", body)
        self.assertIn(b"#OFFSET:0;", body)
        self.assertIn(b"#STOPS:2=0.25;", body)
        self.open("0/0")
        self.save(dict(timing={"OFFSET":"0.05"}))
        self.assertEqual(self.file.read_bytes(), body.replace(b"#OFFSET:-0.25;", b"#OFFSET:0.05;"))

    def test_conflicts_and_access(self):
        self.open()
        self.app.readonly = True
        with self.assertRaisesRegex(ValueError, "read-only"):
            self.save(CHANGE)
        with self.assertRaisesRegex(ValueError, "read-only"):
            self.undo()
        self.app.readonly = False
        with self.assertRaisesRegex(ValueError, "confirm"):
            self.save(CHANGE, confirm=False)
        with self.assertRaises(ValueError):
            self.save(CHANGE, key="../0")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(CHANGE, hash="bad")
        self.file.write_bytes(HEADER + HARD)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.save(CHANGE)
        self.assertEqual(self.file.read_bytes(), HEADER + HARD)

    def test_reject_lossy_or_injected_data(self):
        self.open()
        for change in [dict(CHANGE, baseline="0000"), dict(CHANGE, rows="0000;\n#MUSIC:x"),
                       dict(CHANGE, rows="2000\n0000"), dict(difficulty="None"),
                       dict(difficulty="Easy", meter="0"), dict(timing={"BPMS":"0=-1"}),
                       dict(timing={"OFFSET":"nan"}), dict(timing={"STOPS":"0=2;#TITLE:X"}),
                       dict(timing={"BGCHANGES":"0=movie.avi"})]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(change)
        self.assertEqual(self.file.read_bytes(), HEADER + EASY + HARD)
        self.assertIsNone(install.latest(self.app.catalog, self.song)[0])

    def test_duplicate_and_corrupt_backup(self):
        self.open()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.save(CHANGE, copy=True)
        self.save(CHANGE)
        self.open()
        journal, _ = install.latest(self.app.catalog, self.song)
        journal.with_suffix(".bak").write_bytes(b"untrusted")
        with self.assertRaisesRegex(ValueError, "backup"):
            self.undo()

    def test_video_and_chart_undo_order(self):
        raw = HEADER.replace(b"#BGCHANGES2:4=overlay.png;", b"") + EASY
        self.file.write_bytes(raw)
        library = self.app.catalog
        library.scan()
        clip = self.root / "clip.mp4"
        clip.write_bytes(b"movie")
        self.song = install.install(library, library.items[self.song["id"]], clip, {})
        with_video = self.file.read_bytes()
        self.open()
        self.save(CHANGE)
        with self.assertRaisesRegex(ValueError, "chart save"):
            install.undo(library, self.song)
        self.open()
        self.undo()
        self.assertEqual(self.file.read_bytes(), with_video)
        install.undo(library, self.song)
        self.assertEqual(self.file.read_bytes(), raw)

    def test_failed_write(self):
        self.open()
        original = install.atomic
        def fail(path, data):
            if path == self.file:
                raise OSError("full")
            original(path, data)
        with mock.patch.object(install, "atomic", fail), self.assertRaises(OSError):
            self.save(CHANGE)
        self.assertIsNone(install.latest(self.app.catalog, self.song)[0])
        self.assertEqual(self.file.read_bytes(), HEADER + EASY + HARD)

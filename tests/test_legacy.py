"""Legacy timing, chart conversion and undo against disposable song folders."""
import errno
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import catalog
import chartedit
import install
import legacy
import manager
import steps


DWI = b"""#TITLE:Legacy;#ARTIST:Artist;#FILE:.\\Test.wav; // #GAP:999;
#GAP:250;#BPM:120;#BPMCHANGE:16=150;#CHANGEBPM:32=90;
#FREEZE:8=500;#SAMPLESTART:15000;#SAMPLELENGTH:0:10.5;
#SINGLE:BASIC:3:4!40204068;
#SINGLE:MANIAC:8:<46>0A0B018;
#DOUBLE:ANOTHER:6:40002000:00200008;
"""
SMA = b"""#TITLE:Legacy;#ARTIST:Artist;#MUSIC:Test.wav;#SMAVERSION:b3.0;
#ROWSPERBEAT:0=192;#BEATSPERMEASURE:0=4;#OFFSET:-0.1;#BPMS:0r=95;
#BANNER:bn.png;#BACKGROUND:bg.jpg;#BGCHANGES:0r=clip.mp4=1=0=0=0,99999=-nosongbg-=1=0=0=0;
#ROWSPERBEAT:0=192;#BEATSPERMEASURE:0=4;#OFFSET:-0.25;#BPMS:0r=120,768r=150;
#STOPS:384r=0.5;#DELAYS:192r=0.125;#TICKCOUNT:0r=2;#SPEED:0r=1,384r=2=0.5s;
#MULTIPLIER:0r=1,576r=2=3;#FAKES:;
#NOTES:pump-single:First:Basic:4:0,0,0,0,0:
10000
02000
00001
03000;
#ROWSPERBEAT:0=192;#OFFSET:0.3;#BPMS:0r=160;#STOPS:;
#NOTES:pump-double::Hard:10:0,0,0,0,0:
1000000000
0100000000
0000000001
0000000010;
"""
SM = b"""#TITLE:Legacy;
#ARTIST:Artist;
#MUSIC:Test.wav;
#BPMS:0=120;
#OFFSET:-0.2;
#BGCHANGES:0=clip.mp4=1=0=0=0;
#NOTES:dance-single:Early\\: A:Light:3:0,0,0,0,0:
1000
0100
0010
0001;
#NOTES:dance-single:Other:Hard:7:0,0,0,0,0:
1001
0100
0010
0001;
"""


class Reading(unittest.TestCase):
    def test_dwi_symbols_subdivisions_holds_and_pads(self):
        def events(stream):
            return chartedit.validate_rows(legacy.dwi_rows("SINGLE", [stream]), 4)
        self.assertEqual(events("4000"), [(0, 0, "1")])
        self.assertEqual(events("4!4040"), [(0, 0, "2"), (48, 0, "3")])
        self.assertEqual(events("<4!42!2>01"), [(0, 0, "2"), (0, 1, "2"), (48, 0, "3"), (48, 1, "3")])
        self.assertEqual(events("<46>!4064"), [(0, 0, "2"), (0, 3, "1"), (48, 3, "1"), (72, 0, "3")])
        self.assertEqual(events("<406>"), [(0, 0, "1"), (2, 3, "1")])
        with self.assertRaises(ValueError):
            events("4(2[8])")
        self.assertEqual([r for r, _, _ in events("4(2)[8]{6}" + chr(96) + "2'4")], [0,24,36,44,47,48])
        for stream in ("4!", "4!4", "2(2", "4<X>", "A!", "1C"):
            with self.subTest(stream=stream), self.assertRaises(ValueError):
                events(stream)
        rows = legacy.dwi_rows("SOLO", ["CMD"])
        self.assertEqual([x[1] for x in chartedit.validate_rows(rows, 6)], [1,1,4,4])

    def test_sma_chart_timing_and_song_tags(self):
        converted = legacy.to_ssc(SMA, ".sma")
        section = chartedit.Sheet(converted, 0, True)
        # These match the native StepMania 6 cache. The timing tags before
        # the first NOTES modify the song, except for buffered BPMs and stops.
        self.assertEqual(section.timing, dict(OFFSET="0.3", BPMS="0=120,4=150", STOPS="2=0.5"))
        for timing in (b"#OFFSET:-0.25;", b"#DELAYS:1=0.125;", b"#TICKCOUNTS:0=2;",
                       b"#COMBOS:0=1,3=2=3;", b"#TIMESIGNATURES:0=4=4;",
                       b"#SPEEDS:0=1=0=0,2=2=0.5=1;"):
            self.assertIn(timing, converted[:section.header_end])
        self.assertIn(b"#BGCHANGES:0=clip.mp4=1=0=0=0,99999=-nosongbg-", converted)
        self.assertIn(b"#BACKGROUND:bg.jpg;", converted)
        self.assertIn(b"#BANNER:bn.png;", converted)
        self.assertIn(b"#BPMS:0=95;", converted)
        self.assertEqual(chartedit.Sheet(converted, 1, True).timing, {"BPMS":"0=160", "OFFSET":"0"})

    def test_simple_sma_with_one_row_grid_and_shared_timing(self):
        raw = SM.replace(b"#BPMS:0=120;", b"#ROWSPERBEAT:0=96;#BPMS:0r=120,192r=150;")
        saved, _, _ = chartedit.revise(raw, ".sma", 0, dict(meter="5"), False)
        sections = list(steps.sections(saved))
        self.assertEqual([c["BPMS"] for c, _ in sections], ["0=120,2=150"] * 2)
        with self.assertRaises(ValueError):
            legacy.to_ssc(raw.replace(b"0=96", b"0=0"), ".sma")

    def test_dwi_title_and_fallback_difficulty(self):
        raw = DWI.replace(b"#TITLE:Legacy;", b"#TITLE:Legacy (Mix);").replace(b"MANIAC", b"UNRATED")
        doc = legacy.to_ssc(raw, ".dwi")
        self.assertIn(b"#TITLE:Legacy;", doc)
        self.assertIn(b"#SUBTITLE:(Mix);", doc)
        self.assertEqual(chartedit.Sheet(doc, 1, True).difficulty, "Hard")

    def test_solo_is_editable_and_couple_is_preserved(self):
        source = DWI + b"#SOLO:LIGHT:5:2C80D060;#COUPLE:HEAVY:7:24000600:00402008;"
        document = legacy.to_ssc(source, ".dwi")
        result = list(steps.sections(document))
        self.assertEqual([tags["STEPSTYPE"] for tags, _ in result][-2:], ["dance-solo", "dance-couple"])
        solo = chartedit.Sheet(document, len(result) - 2, True)
        self.assertEqual((solo.layout, solo.width), ("dance-solo", 6))
        self.assertTrue(chartedit.validate_rows(result[-2][1], 6))
        self.assertTrue(chartedit.validate_rows(result[-1][1], 8))


class Conversion(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "Songs" / "Pack" / "Song"
        self.folder.mkdir(parents=True)
        (self.folder / "Test.wav").touch()
        self.target = self.folder / "Song.ssc"

    def start(self, ext, body):
        self.file = self.target.with_suffix(ext)
        self.file.write_bytes(body)
        self.restart()

    def restart(self):
        self.app = manager.Manager(self.root, self.root / "cache", False)
        with self.app.scan_lock:
            self.song = next(iter(self.app.catalog.items.values()))

    def command(self, action, **data):
        return self.app.command(action, dict(song=self.song["id"], stamp=self.song["stamp"], **data))

    def open(self, key):
        doc = self.command("edit-open", key=key)
        self.info = dict(key=key, hash=doc["hash"], confirm=True, exportOnly=doc["exportOnly"])
        return doc

    def save(self, changes=None, copy=False, undo=False):
        result = self.command("edit-undo" if undo else "edit-save", **self.info, changes=changes, copy=copy)
        self.song = result["song"]
        return result["key"]

    def test_dwi_previews_and_modern_edit_then_undo_after_restart(self):
        self.start(".DWI", DWI)
        original = [(x["difficulty"], x["meter"]) for x in self.command("charts")]
        self.assertEqual(original, [("Easy","3"), ("Hard","8"), ("Medium","6")])
        with mock.patch.object(self.app.media, "music", return_value={"audio":"ok"}) as media:
            easy = self.command("chart", key="0/0")
            double = self.command("chart", key="0/2")
        media.assert_called_with(self.folder / "Test.wav")
        self.assertEqual([n["col"] for n in double["notes"]], [0,5,1,6])
        self.assertEqual(easy["notes"][0]["hold"], 2)
        self.assertEqual([(p["beat"],p["hit"],p["after"]) for p in easy["points"][:3]],
                         [(0,.25,.25),(2,1.25,1.75),(4,2.75,2.75)])
        doc = self.open("0/0")
        self.assertTrue(doc["converting"])
        self.assertFalse(doc["exportOnly"])
        self.assertEqual(doc["destination"], self.target.name)
        base = list(steps.sections(doc["source"].encode()))[0][1]
        changes = dict(baseline=base, rows=base.replace("2000","4000"), timing={"WARPS":"6=0.5"})
        self.assertEqual(self.save(changes), "0/0")
        self.assertEqual(self.file.read_bytes(), DWI)
        self.assertEqual(self.song["chart"], self.target.name)
        body = self.target.read_bytes()
        self.assertTrue(body.startswith(b"#VERSION:0.83;"))
        self.assertIn(b"#MUSIC:Test.wav;", body)
        self.assertIn(b"#SAMPLESTART:15;", body)
        self.assertIn(b"#SAMPLELENGTH:10.5;", body)
        self.assertIn(b"#BPMS:0=120,4=150,8=90;", body)
        self.assertNotIn(b"#SINGLE:", body)
        self.assertEqual(len(list(steps.sections(body))), len(original))
        self.assertEqual(self.command("chart", key="0/0")["notes"][0]["type"], "Roll")
        self.restart()
        self.assertTrue(self.open("0/0")["undoConversion"])
        self.save(dict(meter="7"))
        self.assertFalse(self.open("0/0")["undoConversion"])
        self.save(undo=True)
        self.assertEqual(self.target.read_bytes(), body)
        self.open("0/0")
        self.assertEqual(self.save(undo=True), "0/0")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.file.read_bytes(), DWI)
        self.assertEqual(self.song["chart"], self.file.name)
        self.assertEqual(catalog.Catalog(self.root, self.root / "cache").items[self.song["id"]], self.song)

    def test_native_sma_movie_install_changes_only_the_movie(self):
        self.start(".sma", SMA)
        self.assertFalse(self.song["block"])
        self.assertEqual((self.song["title"], self.song["music"], self.song["offset"]), ("Legacy", "Test.wav", "-0.1"))
        info = self.command("detail")["playback"]
        self.assertEqual((info["beat"], info["timing"][0]["bpm"]), (0, 95))
        clip = self.root / "new.mp4"
        clip.write_bytes(b"replacement")
        changed = install.install(self.app.catalog, self.song, clip, {})
        self.assertEqual(self.file.read_bytes(), SMA.replace(b"clip.mp4", changed["video"].encode()))
        self.assertFalse(self.target.exists())
        self.restart()
        self.command("undo", confirm=True)
        self.assertEqual(self.file.read_bytes(), SMA)
        self.assertFalse(self.target.exists())

    def test_sma_without_background_inserts_one_before_timing(self):
        body = SMA.replace(b"#BGCHANGES:0r=clip.mp4=1=0=0=0,99999=-nosongbg-=1=0=0=0;", b"")
        body = body.replace(b"0r=95", b"0r=95,384r=140")
        self.start(".sma", body)
        self.assertFalse(self.song["block"])
        info = self.command("detail")["playback"]
        self.assertEqual(info["timing"][1]["beat"], 2)
        revised = catalog.patch(body, "added.mp4", {"beat": 4, "loop": True})
        self.assertEqual(revised, body.replace(b"#ROWSPERBEAT:",
                         b"#BGCHANGES:4.000=added.mp4=1.000=1=1=1;\n#ROWSPERBEAT:", 1))
        self.assertIn(b"added.mp4", legacy.to_ssc(revised, ".sma"))

    def test_sma_copy_preserves_all_difficulties_and_uses_chart_timing(self):
        self.start(".sma", SMA)
        chart = self.command("chart", key="0/0")
        self.assertEqual(chart["points"][1]["hit"], .7)
        self.assertIn("autogen", chart)
        doc = self.open("0/0")
        self.assertIn("BPMS", doc["localTiming"])
        self.assertEqual(self.save(dict(difficulty="Medium", meter="6", timing={"OFFSET":"-0.45"}), True), "0/2")
        self.assertEqual(self.file.read_bytes(), SMA)
        sections = list(steps.sections(self.target.read_bytes()))
        self.assertEqual([meta["OFFSET"] for meta, _ in sections], ["0.3", "0", "-0.45"])
        self.assertEqual(self.open("0/2")["difficulty"], "Medium")
        self.assertEqual(self.save(undo=True), "0/0")
        self.assertFalse(self.target.exists())

    def test_sm_creates_ssc_and_can_add_new_timing_features(self):
        self.start(".sm", SM)
        self.open("0/1")
        self.assertEqual(self.save(dict(timing={"DELAYS":"1=0.1"})), "0/1")
        saved = self.target.read_bytes()
        self.assertIn(b"#BGCHANGES:0=clip.mp4=1=0=0=0;", saved)
        self.assertIn(b"#DELAYS:1=0.1;", saved)
        self.assertEqual(len(list(steps.sections(saved))), 2)
        self.assertEqual(self.file.read_bytes(), SM)
        self.open("0/0")
        self.assertEqual(self.save(undo=True), "0/1")

    def test_cannot_replace_existing_or_linked_destination(self):
        self.start(".dwi", DWI)
        self.open("0/0")
        other = self.root / "other"
        other.write_bytes(b"must not change")
        self.target.symlink_to(other)
        with self.assertRaises(ValueError):
            self.save(dict(meter="6"))
        self.assertTrue(self.open("0/0")["exportOnly"])
        self.assertEqual(other.read_bytes(), b"must not change")
        self.assertIsNone(install.latest(self.app.catalog, self.song)[0])
        self.target.unlink()
        self.open("0/0")

        def collision(source, dest):
            dest.write_bytes(b"someone else")
            raise FileExistsError("race")

        with mock.patch("install.os.link", side_effect=collision), self.assertRaises(FileExistsError):
            self.save(dict(meter="6"))
        self.assertEqual(self.target.read_bytes(), b"someone else")
        self.assertEqual(self.file.read_bytes(), DWI)
        self.assertIsNone(install.latest(self.app.catalog, self.song)[0])

    def test_on_a_drive_without_hard_links(self):
        self.start(".sm", SM)
        self.open("0/0")
        with mock.patch("install.os.link", side_effect=OSError(errno.ENOTSUP, "not supported")):
            self.save(dict(meter="4"))
            with self.assertRaises(FileExistsError):
                install.atomic(self.target, b"wrong", create=True)
        self.assertEqual(self.file.read_bytes(), SM)
        self.assertEqual(self.open("0/0")["meter"], "4")
        self.save(undo=True)
        self.assertFalse(self.target.exists())

    def test_external_changes_prevent_conversion_undo(self):
        self.start(".sm", SM)
        self.open("0/0")
        self.save(dict(meter="4"))
        self.file.write_bytes(SM + b"\n// External edit")
        self.restart()
        self.open("0/0")
        with self.assertRaises(ValueError):
            self.save(undo=True)
        self.assertTrue(self.target.exists())
        self.file.write_bytes(SM)
        self.target.write_bytes(self.target.read_bytes() + b"\n// External edit")
        self.restart()
        self.open("0/0")
        with self.assertRaises(ValueError):
            self.save(undo=True)
        self.assertTrue(self.target.exists())

    def test_preserves_video_history(self):
        self.start(".dwi", DWI)
        clip = self.root / "clip.mp4"
        clip.write_bytes(b"test movie")
        self.song = install.install(self.app.catalog, self.song, clip, {})
        self.open("0/0")
        self.save(dict(meter="4"))
        self.assertEqual(self.song["video"], self.song["movies"][0])
        self.open("0/0")
        self.save(undo=True)
        restored = install.undo(self.app.catalog, self.song)
        self.assertEqual(restored["movies"], [])
        self.assertEqual(self.file.read_bytes(), DWI)

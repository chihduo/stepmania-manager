"""Run from VideoManager with python3 -m unittest discover -s tests."""
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import subprocess
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request

import catalog
import install
import manager
import media
import noteskin

CHART = (b"\xef\xbb\xbf#TITLE:Demo;\r\n#ARTIST:Test;\r\n#MUSIC:track.wav;\r\n"
         b"#BGCHANGES:;\r\n#NOTEDATA:;\r\n#NOTES:\r\n0000\r\n;\r\n")


def snapshot(root):
    return {str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in root.rglob("*") if f.is_file()}


class Library(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name).resolve() / "Game path"
        self.cache = self.game.parent / "cache"
        self.cache.mkdir()
        self.folder = self.game / "Songs" / "Pack" / "Name ! & 字"
        self.folder.mkdir(parents=True)
        self.chart = self.folder / "Dual.ssc"
        self.chart.write_bytes(CHART)
        (self.folder / "Inactive.sm").write_bytes(b"#TITLE:Inactive;\n#BGCHANGES:0=other.mp4;")
        (self.folder / "track.wav").write_bytes(b"sound")
        self.library = catalog.Catalog(self.game, self.cache)

    def scan(self):
        self.library.scan()
        self.assertFalse(self.library.info["errors"])
        return next(iter(self.library.items.values()))

    def test_paths_and_priority(self):
        extra = self.game / "Songs 2" / "Pack" / "Other"
        extra.mkdir(parents=True)
        (extra / "Two.sm").write_bytes(b"#TITLE:Demo;\n#MUSIC:song.ogg;\n#NOTES:0000;")
        (self.folder / "BGA.MP4").write_bytes(b"movie")
        (self.folder / "art.png").write_bytes(b"art")
        s = self.scan()
        self.assertEqual(len(self.library.items), 2)
        self.assertEqual((s["chart"], s["title"], s["thumb"]), ("Dual.ssc", "Demo", "BGA.MP4"))
        with mock.patch("catalog.describe", side_effect=AssertionError("cache missed")):
            self.scan()
        (extra.parent / self.folder.name).mkdir()
        (extra.parent / self.folder.name / "Two.ssc").write_bytes(CHART)
        self.assertIn("Both roots", self.scan()["block"])

    def test_movie_modification_times_refresh_when_opening_song(self):
        active = self.folder / "main.mp4"
        other = self.folder / "Alternate 字.avi"
        self.chart.write_bytes(CHART.replace(b"BGCHANGES:;", b"BGCHANGES:0=main.mp4;"))
        active.touch()
        other.touch()
        os.utime(active, (1700000000, 1700000000))
        os.utime(other, (1600000000, 1600000000))
        app = manager.Manager(self.game, self.cache, True)
        with app.scan_lock:
            song = next(iter(app.catalog.items.values()))
        with mock.patch.object(app.media, "music", return_value={"audio": "track"}):
            detail = app.command("detail", {"song": song["id"]})
            self.assertEqual(detail["movie_mtime_ms"], {active.name: 1700000000000, other.name: 1600000000000})
            os.utime(other, (1750000000, 1750000000))
            active.unlink()
            reopened = app.command("detail", {"song": song["id"]})
            self.assertEqual(reopened["movie_mtime_ms"], {active.name: None, other.name: 1750000000000})
            self.assertEqual(reopened["audio"], "track")

    def test_banner_and_other_video(self):
        self.chart.write_bytes(b"#BANNER:Banner.avi;\n" + CHART)
        (self.folder / "Banner.avi").touch()
        self.assertEqual(self.scan()["kind"], "Check banner")
        (self.folder / "mv-bg.mp4").touch()
        self.chart.write_bytes(CHART.replace(b"BGCHANGES:;", b"BGCHANGES:0.000=mv-bg.mp4=1.000=1=1=0;"))
        s = self.scan()
        self.assertEqual((s["kind"],s["thumb"]), ("Script", "mv-bg.mp4"))
        (self.folder / "mv-bg.mp4").unlink()
        self.assertEqual(self.scan()["kind"], "Broken link")

    def test_centered_movie_install_preserves_chart_and_original_media(self):
        cue = (b"0.000=original.avi=1.000=0=0=1=Centered====,\r\n"
               b"99999=-nosongbg-=1.000=0=0=0 // keep marker\r\n")
        body = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:" + cue + b";")
        self.chart.write_bytes(body)
        (self.folder / "original.avi").write_bytes(b"pack video")
        before = snapshot(self.folder)
        clip = self.cache / "new.mp4"
        clip.write_bytes(b"replacement")
        song = self.scan()
        self.assertEqual((song["block"], song["video"]), ("", "original.avi"))
        installed = install.install(self.library, song, clip, {})
        self.assertEqual(self.chart.read_bytes(), body.replace(b"original.avi", installed["video"].encode()))
        self.assertEqual((self.folder / "original.avi").read_bytes(), b"pack video")
        install.undo(self.library, installed)
        self.assertEqual(snapshot(self.folder), before)

    def test_centered_effect_overrides_legacy_loop_and_survives_beat_edits(self):
        cue = b"0=old.avi=1=0=0=0=Centered==CrossFade=="
        body = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:" + cue + b",12=end.png;")
        p = catalog.playback(body)
        self.assertEqual((p["effect"], p["loop"]), ("centered", True))
        moved = catalog.patch(body, "new.mp4", {"beat": 1.5, "loop": True})
        self.assertEqual(moved, body.replace(b"0=old.avi", b"1.500=new.mp4"))
        once = catalog.patch(body, "old.avi", {"loop": False}, keep_movie=True)
        self.assertEqual(once, body.replace(b"Centered", b"StretchNoLoop"))
        self.assertFalse(catalog.playback(once)["loop"])

    def test_centered_support_keeps_unsupported_cues_blocked(self):
        for extra, warning in ((b"Centered=overlay.png===", "second file"),
                               (b"Centered==CustomSlide==", "CustomSlide"),
                               (b"Centered===tint=", "custom colors"),
                               (b"CenteredCustom====", "CenteredCustom")):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, warning):
                body = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:0=old.avi=1=0=0=1=" + extra + b";")
                catalog.patch(body, "new.mp4")

    def test_extended_standard_tag_keeps_all_other_bytes(self):
        cue = (b"0.000=old.avi=1.000=0=0=0=StretchNoLoop====,\r\n"
               b"99999=-nosongbg-=1.000=0=0=0 // preserve this marker\r\n")
        body = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:" + cue + b";")
        self.assertEqual(catalog.patch(body, "new.mp4"), body.replace(b"old.avi", b"new.mp4"))

    def test_single_early_movie_with_crossfade_install_and_undo(self):
        # A negative fractional beat, a standard transition and the loader's
        # -nosongbg- marker describe just one movie, even across two lines.
        cue = (b"-0.483=Original Movie.mp4=1.000=1=0=0=StretchNoLoop==CrossFade==,\r\n"
               b"99999=-nosongbg-=1.000=0=0=0 // keep the marker\r\n")
        body = CHART.replace(b"#BGCHANGES:;", b"#OFFSET:-0.221000;\r\n#BPMS:0.000000=125.999992,8=140;\r\n"
                            b"#BGCHANGES:" + cue + b";")
        self.chart.write_bytes(body)
        (self.folder / "Original Movie.mp4").write_bytes(b"original")
        before = snapshot(self.folder)
        song = self.scan()
        self.assertEqual((song["block"], song["video"], song["movie_beat"]), ("", "Original Movie.mp4", -.483))
        self.assertAlmostEqual(song["movie_lead"], 23 / 48 * 60 / 125.999992)
        self.assertAlmostEqual(float(song["offset"]) + song["movie_lead"], .00717461766)
        clip = self.cache / "cut.mp4"
        clip.write_bytes(b"replacement")
        updated = install.install(self.library, song, clip, {})
        self.assertEqual(self.chart.read_bytes(), body.replace(b"Original Movie.mp4", updated["video"].encode()))
        self.assertEqual(self.scan()["movie_beat"], song["movie_beat"])
        install.undo(self.library, updated)
        self.assertEqual(snapshot(self.folder), before)

    def test_one_movie_and_timed_stills_install_twice_and_undo(self):
        # The comment repeats the movie cue. Only the real filename may change.
        cues = (b"// 0=Intro.avi, keep these notes\r\n"
                b"   0=Intro.avi=1.000=0=0=0=StretchNoLoop====,\r\n"
                b" 128.5=Black.PNG=1=0=0=1=Stretch==CrossFade==,\r\n"
                b" 144=Ending.jpg,\r\n99999=-nosongbg-=1.000=0=0=0 // preserve\r\n")
        body = CHART.replace(b"#BGCHANGES:;", b"#BGCHANGES1:" + cues + b";")
        self.chart.write_bytes(body)
        (self.folder / "Intro.avi").write_bytes(b"original")
        (self.folder / "Black.PNG").write_bytes(b"black")
        before = snapshot(self.folder)
        song = self.scan()
        self.assertEqual(song["block"], "")
        self.assertEqual(song["targets"], ["Intro.avi", "Black.PNG", "Ending.jpg"])
        clip = self.cache / "cut.mp4"
        clip.write_bytes(b"replacement")
        first = install.install(self.library, song, clip, {})
        self.assertEqual(first["kind"], "Managed")
        self.assertEqual(first["targets"], [first["video"], "Black.PNG", "Ending.jpg"])
        expected = body.replace(b"0=Intro.avi=", b"0=" + first["video"].encode() + b"=")
        self.assertEqual(self.chart.read_bytes(), expected)
        second = install.install(self.library, first, clip, {})
        restored = install.undo(self.library, second)
        self.assertEqual(self.chart.read_bytes(), expected)
        install.undo(self.library, restored)
        self.assertEqual(snapshot(self.folder), before)

    def test_fractional_movie_start_followed_by_an_ending_image(self):
        raw = (b"#TITLE:Demo;\r\n#MUSIC:track.wav;\r\n#OFFSET:1.020;\r\n#BPMS:0.000=148.480;\r\n"
               b"#BGCHANGES:3.500=old video.avi=1.000=1=0=1,\r\n"
               b"267.000=ending.jpg=1.000=1=0=1,\r\n"
               b"99999=-nosongbg-=1.000=0=0=0 // keep this directive\r\n;\r\n"
               b"#NOTES:dance-single::Easy:2:0,0,0,0,0:\r\n1000\r\n0100\r\n0010\r\n0001\r\n;\r\n")
        self.chart.unlink()
        self.chart = self.folder / "Inactive.sm"
        self.chart.write_bytes(raw)
        song = self.scan()
        self.assertEqual((song["block"], song["movie_beat"]), ("", 3.5))
        self.assertAlmostEqual(-song["movie_lead"] - float(song["offset"]), 0.39433189655)
        self.assertEqual(catalog.patch(raw, "new.mp4"), raw.replace(b"old video.avi", b"new.mp4"))

    def test_delayed_movie_between_stills_uses_song_timing(self):
        cues = b"0=intro.png,4=Movie.MP4,88=end.png"
        body = CHART.replace(b"#BGCHANGES:;", b"#OFFSET:-.2;\n#BPMS:0=120,2=60;\n"
                            b"#STOPS:1=.5;\n#DELAYS:4=.25;\n#BGCHANGES:" + cues + b";")
        self.chart.write_bytes(body)
        song = self.scan()
        self.assertEqual((song["block"], song["movie_beat"], song["movie_lead"]), ("", 4, -3.75))
        self.assertEqual(catalog.patch(body, "new.mp4"), body.replace(b"Movie.MP4", b"new.mp4"))
        self.assertAlmostEqual(catalog.movie_lead(4, {"BPMS": "0=120,2=60", "STOPS": "1=.5"}), -3.5)
        self.assertIsNone(catalog.movie_lead(4, {"BPMS": "bad"}))

    def test_commas_inside_a_known_local_movie_name(self):
        name = "One Shot, Two, Three.avi"
        movie = self.folder / name
        cue = b"0=" + name.encode() + b"=1=0=0=1,20=still.jpg"
        body = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:" + cue + b";")
        self.chart.write_bytes(body)
        self.assertTrue(self.scan()["block"], "Do not guess which commas belong to a missing file")
        movie.write_bytes(b"original")
        song = self.scan()
        self.assertEqual((song["block"], song["targets"]), ("", [name, "still.jpg"]))
        self.assertEqual(install.preflight(self.library, song, None)["following"], 20)
        clip = self.cache / "clip.mp4"
        clip.write_bytes(b"verified")
        before = snapshot(self.folder)
        updated = install.install(self.library, song, clip, {}, playback={"beat": 3})
        self.assertIn(b"3.000=" + updated["video"].encode() + b"=1=0=0=1,20=still.jpg", self.chart.read_bytes())
        install.undo(self.library, updated)
        self.assertEqual(snapshot(self.folder), before)
        with self.assertRaises(ValueError):
            catalog.patch(CHART.replace(b"BGCHANGES:;", b"BGCHANGES:0=one.avi,8=two.avi;"),
                          "new.mp4", movie_names=["one.avi,8=two.avi"])

    def test_repeated_movie_cues_replace_all_references_and_undo(self):
        cues = (b"// 0=video.avi is a comment, preserve it\r\n"
                b"20=VIDEO.AVI=1=0=0=0=StretchNoLoop==CrossFade==,\r\n"
                b"0=video.avi,8=freeze.png,12=Video.Avi=1=1=0=1=Centered====,\r\n"
                b"99999=-nosongbg-=1.000=0=0=0 // leave this marker\r\n")
        body = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:" + cues + b";")
        self.chart.write_bytes(body)
        (self.folder / "video.avi").write_bytes(b"pack movie")
        song = self.scan()
        self.assertEqual((song["block"], song["movie_beat"]), ("", 0))
        before = snapshot(self.folder)
        info = install.preflight(self.library, song, None)
        self.assertEqual((info["occurrences"], info["following"]), (3, 8))
        self.assertEqual(snapshot(self.folder), before)
        self.assertFalse((self.game / "StepMania-Video-Backups").exists())
        clip = self.cache / "replacement.mp4"
        clip.write_bytes(b"verified")
        for changes in ({"loop": False}, {"beat": 2}):
            with self.assertRaisesRegex(ValueError, "several beats"):
                install.install(self.library, song, clip, {}, playback=changes)
        updated = install.install(self.library, song, clip, {})
        name = updated["video"].encode()
        self.assertEqual(self.chart.read_bytes(), body.replace(b"VIDEO.AVI", name)
                         .replace(b"video.avi,", name + b",").replace(b"Video.Avi", name))
        self.assertEqual(updated["targets"], [updated["video"]] * 2 + ["freeze.png", updated["video"]])
        install.undo(self.library, updated)
        self.assertEqual(snapshot(self.folder), before)
        simple = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:0=video.avi,8=video.avi;")
        self.assertEqual(catalog.patch(simple, "new.mp4"), simple.replace(b"video.avi", b"new.mp4"))

    def test_repeated_music_alias_and_single_file_effects(self):
        for effect in (b"UpperLeft", b"StretchNormalAlignLeft", b"StretchNormalGreen",
                       b"StretchNormalBlue", b"StretchNormalRed"):
            body = CHART.replace(b"#BGCHANGES:;", b"#ANIMATIONS:0=scene.avi=1=0=0=1=" + effect + b"====;")
            body += b"#MUSIC:TRACK.wav;\r\n"
            self.chart.write_bytes(body)
            self.assertFalse(self.scan()["block"])
            self.assertEqual(catalog.patch(body, "new.mp4"), body.replace(b"scene.avi", b"new.mp4"))
            with self.assertRaises(ValueError):
                catalog.patch(body + b"#BGCHANGES:0=other.avi;\n", "new.mp4")

    def test_install_preflight_rechecks_changes_and_interrupted_operations(self):
        song = self.scan()
        with self.assertRaisesRegex(ValueError, "interrupted"):
            install.preflight(self.library, song, {"state": "pending"})
        self.chart.write_bytes(CHART + b"// outside edit\r\n")
        with self.assertRaisesRegex(ValueError, "song changed"):
            install.preflight(self.library, song, None)
        self.assertFalse((self.game / "StepMania-Video-Backups").exists())

    def test_ambiguous_or_unsafe_sequences_remain_protected(self):
        for cues in (b"0=scene.png,64=outro.png", b"0=video.avi,8=other.avi",
                     b"0=video.avi,0=video.avi", b"0=video.avi,8=video.avi=1=0=0=1=Custom",
                     b"0=intro.mp4,8=still.jpg,12=video.avi", b"0=video.mp4,0=still.jpg",
                     b"0=still.png,0.001=video.mp4", b"0=video.avi,2=../outside.jpg",
                     b"0=old.avi=1.5,12=outro.png", b"0=old.avi,16=outro.png=1=0=0=1=Custom",
                     b"0=old.avi,12=outro.png=1=0=0=1==other.mp4", b"0=video.mp4,broken",
                     b"0=old.avi,32=outro.png;\n#BGCHANGES2:1=other.mp4"):
            with self.subTest(cues=cues):
                body = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:" + cues + b";")
                with self.assertRaises(ValueError):
                    catalog.patch(body, "new.mp4")

    def test_early_start_and_stock_transition_are_independent(self):
        for cue in (b"-.5=old.avi", b"-1.250=old.avi=1=0=1=0=StretchRewind====",
                    b"0=old.avi=1=0=0=0=Stretch==CrossFade==", b"0=old.avi=1=0=0=0===SlideUp=="):
            with self.subTest(cue=cue):
                body = CHART.replace(b"#BGCHANGES:;", b"#BGCHANGES1:" + cue + b";")
                self.assertEqual(catalog.patch(body, "new.mp4"), body.replace(b"old.avi", b"new.mp4"))
        for bpms in ("", "0=0", "0=nan", "0=broken"):
            self.assertIsNone(catalog.movie_lead(-.5, {"BPMS": bpms}))

    def test_insert_before_steps_and_preserve_encoding(self):
        body = CHART.replace(b"#BGCHANGES:;\r\n", b"").replace(b"Test", b"\xffTest")
        self.assertEqual(catalog.patch(body, "new.mp4"), body.replace(b"#NOTEDATA:",
                         b"#BGCHANGES:0.000=new.mp4=1.000=1=1=0;\r\n#NOTEDATA:"))

    def test_lone_marker_and_multiple_music_files(self):
        sentinel = b"99999=-nosongbg-=1.000=0=0=0"
        raw = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:" + sentinel + b";")
        self.assertIn(b"new.mp4=1.000=1=1=0," + sentinel, catalog.patch(raw, "new.mp4"))
        self.chart.write_bytes(raw + b"#MUSIC:other.ogg;\n")
        self.assertIn("Several music", self.scan()["block"])

    def test_save_late_movie_without_copying_and_undo(self):
        movie = self.folder / "Video.mp4"
        movie.write_bytes(b"original")
        original = CHART.replace(b"BGCHANGES:;", b"BGCHANGES:1=video.mp4;")
        self.chart.write_bytes(original)
        song = self.scan()
        self.assertFalse(song["block"])
        self.assertTrue(catalog.playback(original)["loop"])
        stamp = movie.stat().st_mtime_ns
        files = snapshot(self.folder)
        updated = install.install(self.library, song, None, {}, playback={"beat": 3.5, "loop": False})
        self.assertEqual(updated["movie_beat"], 3.5)
        self.assertEqual(self.chart.read_bytes(), original.replace(b"1=video.mp4", b"3.500=video.mp4=1.000=0=0=0"))
        self.assertEqual(install.latest(self.library, updated)[1]["kind"], "playback")
        self.assertEqual(updated["movies"], [movie.name])
        self.assertEqual(movie.stat().st_mtime_ns, stamp)
        install.undo(self.library, updated)
        self.assertEqual(snapshot(self.folder), files)
        self.assertEqual(movie.stat().st_mtime_ns, stamp)

    def test_playback_during_install_and_stacked_undo(self):
        clip = self.cache / "cut.mp4"
        clip.write_bytes(b"example")
        files = snapshot(self.folder)
        song = install.install(self.library, self.scan(), clip, {}, playback={"beat": -1.25, "loop": True})
        expected = b"-1.250=" + song["video"].encode() + b"=1.000=1=1=1"
        self.assertIn(expected, self.chart.read_bytes())
        updated = install.install(self.library, song, None, {}, playback={"loop": False})
        self.assertIn(expected[:-1] + b"0", self.chart.read_bytes())
        restored = install.undo(self.library, updated)
        self.assertIn(expected, self.chart.read_bytes())
        self.assertTrue((self.folder / restored["video"]).exists())
        install.undo(self.library, restored)
        self.assertEqual(snapshot(self.folder), files)

    def test_playback_preserves_other_cues_and_named_effects(self):
        cue = b"3.500=old.avi=1=1=0=1=StretchNoLoop==CrossFade=="
        raw = CHART.replace(b"BGCHANGES:;", b"BPMS:0=120;\r\n#BGCHANGES:0=intro.png,\r\n"
                            b"// 3.500=old.avi, keep this comment\r\n " + cue +
                            b",267=outro.jpg,99999=-nosongbg-=1=0=0=0;")
        info = catalog.playback(raw)
        self.assertEqual((info["previous"], info["beat"], info["following"], info["loop"]), (0, 3.5, 267, False))
        self.assertEqual(info["timing"][0]["bpm"], 120)
        new = catalog.patch(raw, "new.mp4", {"beat": 8, "loop": True})
        self.assertEqual(new, raw.replace(cue, b"8.000=new.mp4=1=1=0=1=StretchNormal==CrossFade=="))
        self.assertTrue(catalog.playback(new)["loop"])
        self.assertEqual(catalog.patch(new, "old.avi", {"beat": 3.5, "loop": False}),
                         raw.replace(b"=1=StretchNoLoop", b"=0=StretchNoLoop"))
        for beat in (-1, .001, 266.999, 270):
            with self.subTest(beat=beat), self.assertRaisesRegex(ValueError, "timed image"):
                catalog.patch(raw, "new.mp4", {"beat": beat})

    def test_settings_for_implicit_movies_and_malformed_inputs(self):
        movie = self.folder / "背景.mp4"
        movie.write_bytes(b"movie")
        self.assertFalse(catalog.playback(CHART)["loop"])
        song = install.install(self.library, self.scan(), None, {}, playback={"loop": True})
        self.assertIn(movie.name.encode(), self.chart.read_bytes())
        self.assertTrue(catalog.playback(self.chart.read_bytes())["loop"])
        install.undo(self.library, song)
        self.assertEqual(self.chart.read_bytes(), CHART)
        for value in ([], {"rate": 1}, {"beat": True}, {"loop": 1}, {"beat": -10000},
                      {"beat": float("inf")}, {"beat": float("nan")}, {"beat": "3"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                catalog.patch(CHART, "new.mp4", value)

    def test_protect_complex_charts(self):
        for cue in (b"#BGCHANGES:0=one.mp4,8=two.mp4;", b"#BGCHANGES2:0=top.png;",
                    b"#FGCHANGES:1=foreground;", b"#BGCHANGES:0=../shared.mp4;",
                    b"#BGCHANGES:0=film.mp4=1.5;",
                    b"#BGCHANGES:0=film.mp4=1=1=0=1=Custom;",
                    b"#BGCHANGES:-10000=film.mp4;", b"#BGCHANGES:-nan=film.mp4;",
                    b"#BGCHANGES:-.483=film.mp4=1=1=0=0=StretchNoLoop=overlay.jpg=CrossFade==;",
                    b"#BGCHANGES:-.483=film.mp4=1=1=0=0=StretchNoLoop==Custom==;",
                    b"#BGCHANGES:-.483=film.mp4=1=1=0=0=StretchNoLoop==CrossFade=tint=;",
                    b"#BGCHANGES:-.483=film.mp4,2=next.mp4;",
                    b"#BGCHANGES:0=film.mp4;\n#BGCHANGES:;"):
            with self.subTest(cue=cue), self.assertRaises(ValueError):
                catalog.patch(CHART.replace(b"#BGCHANGES:;", cue), "new.mp4")

    def test_symlinks_and_path_escape(self):
        (self.folder / "linked.mp4").symlink_to(self.chart)
        self.assertFalse(self.scan()["movies"])
        for name in ["linked.mp4", "../name", "/tmp/invalid", r"..\name", "C:file"]:
            with self.assertRaises(ValueError):
                catalog.local_file(self.folder, name)

    def test_install_undo_and_backup(self):
        clip = self.cache / "cut.mp4"
        clip.write_bytes(b"example")
        (self.folder / "original.avi").write_bytes(b"movie")
        old = snapshot(self.folder)
        song = install.install(self.library, self.scan(), clip, {})
        self.assertEqual(song["kind"], "Managed")
        self.assertEqual((self.folder / song["video"]).read_bytes(), clip.read_bytes())
        self.assertEqual((self.folder / "original.avi").read_bytes(), b"movie")
        self.assertEqual(install.latest(self.library, song)[0].with_suffix(".bak").read_bytes(), CHART)
        install.undo(self.library, song)
        self.assertEqual(snapshot(self.folder), old)
        self.assertEqual(install.latest(self.library, song), (None, None))

    def dwi_song(self):
        self.chart.unlink()
        (self.folder / "Inactive.sm").unlink()
        self.chart = self.folder / "Dance.DWI"
        self.chart.write_bytes(b"// #FILE:ignore.wav;\r\n#TITLE:Demo;#FILE:TRACK.WAV;\r\n"
                               b"#BPM:120;#GAP:250;\r\n#SINGLE:BASIC:1:24682468;\r\n")
        (self.folder / "sample.ogg").write_bytes(b"preview")
        clip = self.cache / "cut.mp4"
        clip.write_bytes(b"movie")
        return clip

    def test_dwi_installs_one_movie_without_rewriting_the_chart(self):
        clip = self.dwi_song()
        original, modified = snapshot(self.folder), self.chart.stat().st_mtime_ns
        song = self.scan()
        self.assertEqual((song["block"], song["music"], float(song["offset"])), ("", "track.wav", -.25))
        first = install.install(self.library, song, clip, {})
        self.assertEqual((first["kind"], first["movies"]), ("Managed", [first["video"]]))
        self.assertEqual((self.folder / first["video"]).read_bytes(), b"movie")
        old = snapshot(self.folder)
        clip.write_bytes(b"another movie")
        second = install.install(self.library, self.scan(), clip, {})
        self.assertEqual(second["movies"], [second["video"]])
        self.assertNotEqual(second["video"], first["video"])
        self.assertEqual(install.latest(self.library, second)[0].with_suffix(".movie").read_bytes(), b"movie")
        restored = install.undo(self.library, self.scan())
        self.assertEqual(snapshot(self.folder), old)
        install.undo(self.library, restored)
        self.assertEqual(snapshot(self.folder), original)
        self.assertEqual(self.chart.stat().st_mtime_ns, modified)

    def test_dwi_replaces_and_restores_an_existing_pack_movie(self):
        clip = self.dwi_song()
        previous = self.folder / "Pack Movie.AVI"
        previous.write_bytes(b"original")
        original = snapshot(self.folder)
        song = install.install(self.library, self.scan(), clip, {})
        journal, record = install.latest(self.library, song)
        archive = journal.with_suffix(".movie")
        self.assertFalse(previous.exists())
        self.assertEqual(archive.read_bytes(), b"original")
        self.assertEqual(song["movies"], [song["video"]])
        previous.write_bytes(b"user file")
        with self.assertRaisesRegex(ValueError, "occupies"):
            install.undo(self.library, song)
        self.assertEqual(previous.read_bytes(), b"user file")
        previous.unlink()
        archive.write_bytes(b"modified backup")
        with self.assertRaisesRegex(ValueError, "backup is missing or changed"):
            install.undo(self.library, song)
        self.assertTrue((self.folder / song["video"]).exists())
        archive.write_bytes(b"original")
        # Resuming Undo after the original moved back must not remove that movie.
        install.save_record(journal, record, "restoring")
        archive.rename(previous)
        install.undo(self.library, self.scan())
        self.assertEqual(snapshot(self.folder), original)

    def test_dwi_move_failure_leaves_original_files_and_no_pending_install(self):
        clip = self.dwi_song()
        (self.folder / "pack.mp4").write_bytes(b"original")
        original = snapshot(self.folder)
        song = self.scan()
        with mock.patch.object(Path, "rename", side_effect=OSError("locked")), self.assertRaises(OSError):
            install.install(self.library, song, clip, {})
        self.assertEqual(snapshot(self.folder), original)
        self.assertEqual(install.latest(self.library, song), (None, None))

    def test_dwi_protects_multiple_movies_banners_previews_and_ambiguous_audio(self):
        clip = self.dwi_song()
        for names in (("one.mp4", "two.avi"), ("Banner.avi",), ("preview.mp4",), ("Other.dwi",)):
            with self.subTest(names=names):
                for name in names:
                    (self.folder / name).touch()
                song = self.scan()
                self.assertTrue(song["block"])
                before = snapshot(self.folder)
                with self.assertRaises(ValueError):
                    install.install(self.library, song, clip, {})
                self.assertEqual(snapshot(self.folder), before)
                for name in names:
                    (self.folder / name).unlink()
        (self.folder / "sample.ogg").unlink()
        self.chart.write_bytes(self.chart.read_bytes().replace(b"TRACK.WAV", b".\\track.wav"))
        self.assertEqual(self.scan()["music"], "track.wav")
        self.chart.write_bytes(self.chart.read_bytes().replace(b".\\track.wav", b"../shared.wav"))
        self.assertIn("audio", self.scan()["block"])

    def test_dwi_renamed_audio_and_movie_shared_by_another_chart(self):
        clip = self.dwi_song()
        (self.folder / "sample.ogg").unlink()
        (self.folder / "track.wav").rename(self.folder / "renamed.wav")
        (self.folder / "Été.avi").write_bytes(b"original")
        (self.folder / "extra.bms").write_text("#BMP01 ÉTÉ.AVI")
        song = self.scan()
        self.assertEqual(song["music"], "renamed.wav")
        original = snapshot(self.folder)
        with self.assertRaisesRegex(ValueError, "Another chart"):
            install.install(self.library, song, clip, {})
        self.assertEqual(snapshot(self.folder), original)

    def test_dwi_undo_rejects_a_redirected_movie_destination(self):
        clip = self.dwi_song()
        (self.folder / "previous.avi").write_bytes(b"original")
        song = install.install(self.library, self.scan(), clip, {})
        journal, record = install.latest(self.library, song)
        record["previous_movie"]["name"] = "../outside.mp4"
        install.save_record(journal, record, "installed")
        with self.assertRaises(ValueError):
            install.undo(self.library, song)
        self.assertFalse((self.folder.parent / "outside.mp4").exists())
        self.assertTrue((self.folder / song["video"]).exists())
        self.assertEqual(journal.with_suffix(".movie").read_bytes(), b"original")

    def test_interrupted_copy(self):
        song = self.scan()
        clip = self.cache / "clip.mp4"
        clip.write_bytes(b"movie")
        before = snapshot(self.folder)
        with mock.patch("install.shutil.copyfileobj", side_effect=OSError("out of space")):
            with self.assertRaises(OSError):
                install.install(self.library, song, clip, {})
        self.assertEqual(snapshot(self.folder), before)

    def test_manual_changes_preserved(self):
        song = self.scan()
        clip = self.cache / "clip.mp4"
        clip.write_bytes(b"movie")
        self.chart.write_bytes(CHART + b"\r\n// edit")
        with self.assertRaises(ValueError):
            install.install(self.library, song, clip, {})
        song = install.install(self.library, self.scan(), clip, {})
        self.chart.write_bytes(CHART + b"\r\n// another edit")
        with self.assertRaises(ValueError):
            install.undo(self.library, song)
        self.assertTrue((self.folder / song["video"]).is_file())

    def test_changed_managed_movie_preserved(self):
        clip = self.cache / "clip.mp4"
        clip.write_bytes(b"original")
        song = install.install(self.library, self.scan(), clip, {})
        (self.folder / song["video"]).write_bytes(b"edited externally")
        before = snapshot(self.folder)
        with self.assertRaisesRegex(ValueError, "movie changed"):
            install.undo(self.library, song)
        self.assertEqual(snapshot(self.folder), before)

    def test_youtube_links_and_results(self):
        key = "a_bC-123456"
        for url in (f"https://youtu.be/{key}?si=share", f"https://www.youtube.com/watch?v={key}&t=20s",
                    f"https://music.youtube.com/watch?list=playlist&v={key}", f"https://m.youtube.com/shorts/{key}",
                    f"https://youtube.com/live/{key}?t=30", f"https://www.youtube.com/embed/{key}"):
            with self.subTest(url=url):
                self.assertEqual(media.video_id(url), key)
        for url in ("file:///tmp/test", "https://youtube.com.example.org/watch?v=" + key, "http://localhost/",
                    "https://www.youtube.com/playlist?list=playlist", "https://youtu.be/tooShort"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "single YouTube video"):
                media.video_id(url)
        lines = [dict(id=key, title="Demo cover"), dict(id="01234567890", title="Test Demo", duration=200)]
        with mock.patch("media.run", return_value="\n".join(map(json.dumps, lines))):
            hits = media.search("Test Demo", self.scan())["results"]
        self.assertEqual(hits[0]["title"], "Test Demo")
        self.assertIn("Check artist", hits[1]["flags"])

    def test_youtube_pages_use_raw_positions_and_lookahead(self):
        app = manager.Manager(self.game, self.cache, True)
        with app.scan_lock:
            song = next(iter(app.catalog.items.values()))
        data = dict(song=song["id"], query="Test Demo")
        videos = [dict(id=f"{i:011d}", title=str(i)) for i in range(1, 21)]
        videos[0]["live_status"] = "is_live"
        videos[2]["id"] = None
        pages = ["\n".join(map(json.dumps, videos[start:start+11])) for start in (0, 10, 20)]
        with mock.patch("media.run", side_effect=pages) as run:
            first = app.command("search", data)
            self.assertEqual(len(first["results"]), 8)
            self.assertEqual(first["next"], 10)
            self.assertNotIn(videos[10]["id"], [hit["id"] for hit in first["results"]])
            second = app.command("search", dict(data, offset=first["next"]))
            self.assertEqual(second["results"][0]["id"], videos[10]["id"])
            self.assertEqual(len(second["results"]), 10)
            self.assertIsNone(second["next"])
            self.assertEqual(app.command("search", dict(data, offset=20)), {"results": [], "next": None})
            for i, call in enumerate(run.call_args_list):
                args = call.args[0]
                self.assertIn("--flat-playlist", args)
                self.assertEqual(args[-3:], ["--playlist-items", f"{10*i+1}:{10*i+11}",
                                             f"ytsearch{10*i+11}:Test Demo"])
            for invalid in (-10, "10", 0.5, True, 9):
                with self.assertRaisesRegex(ValueError, "search position"):
                    app.command("search", dict(data, offset=invalid))

    def test_youtube_quality_uses_download_format_and_caches(self):
        key = "abc-123_ABc"
        media.youtube_quality.cache_clear()
        self.addCleanup(media.youtube_quality.cache_clear)
        selected = dict(width=1920, height=1080, fps=59.94)
        formats = [dict(vcodec="none", height=4000), dict(vcodec="vp9", height=2160),
                   dict(vcodec="avc1", height=1080), dict(vcodec="none")]
        with mock.patch("media.run", return_value=json.dumps(selected) + "\n" + json.dumps(formats)) as run:
            expected = dict(**selected, max_height=2160)
            self.assertEqual(media.youtube_quality(key), expected)
            self.assertEqual(media.youtube_quality(key), expected)
            run.assert_called_once()
            args = run.call_args.args[0]
            self.assertIn("--simulate", args)
            self.assertIn("--skip-download", args)
            self.assertEqual(args[args.index("-f") + 1], media.YOUTUBE_FORMAT)
            self.assertEqual(args[-1], "https://www.youtube.com/watch?v=" + key)
            with self.assertRaises(ValueError):
                media.youtube_quality("../not-a-video")

    def test_missing_quality_can_be_retried(self):
        media.youtube_quality.cache_clear()
        self.addCleanup(media.youtube_quality.cache_clear)
        app = manager.Manager(self.game, self.cache, True)
        with app.scan_lock:
            song = next(iter(app.catalog.items.values()))
        data = dict(song=song["id"], url="https://youtu.be/01234567890")
        with mock.patch("media.run", side_effect=[ValueError("Timeout"), "{}", '{"height":720}']) as run:
            self.assertEqual(app.command("quality", data), {})
            self.assertEqual(app.command("quality", data), {})
            self.assertEqual(app.command("quality", data),
                             dict(width=None, height=720, fps=None, max_height=720))
            with self.assertRaises(ValueError):
                app.command("quality", dict(data, url="https://example.com/video"))
            self.assertEqual(run.call_count, 3)

    def test_footing_persists_outside_game_even_in_read_only_mode(self):
        before = snapshot(self.game)
        app = manager.Manager(self.game, self.cache, True)
        with app.scan_lock:
            self.assertEqual(app.list_songs()["footing"], manager.DEFAULT_FOOTING)
        moves = dict(swing="allow", crossed="exclude", bracket="allow")
        chosen = dict(style="Alternating", moves=moves)
        self.assertEqual(app.command("footing", chosen), chosen)
        for bad in (None, {}, dict(chosen, style="Other"), dict(chosen, moves=[]),
                    dict(chosen, moves=dict(moves, swing="invalid")),
                    dict(chosen, moves=dict(moves, bracket="default"))):
            with self.assertRaisesRegex(ValueError, "Footnotes"):
                app.command("footing", bad)
        reopened = manager.Manager(self.game, self.cache, True)
        with reopened.scan_lock:
            self.assertEqual(reopened.list_songs()["footing"], chosen)
            (self.cache / "footing.json").write_text("{")
            self.assertEqual(reopened.list_songs()["footing"], manager.DEFAULT_FOOTING)
        self.assertEqual(snapshot(self.game), before)

    def test_default_noteskin_sheets(self):
        for layout, sheets in noteskin.SHEETS.items():
            with self.subTest(layout=layout):
                self.assertFalse(noteskin.manifest(self.game, layout))
                for name, width, height in sheets.values():
                    path = self.game / "NoteSkins" / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    # Only headers are needed for the server's dimension check.
                    path.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
                                     + width.to_bytes(4, "big") + height.to_bytes(4, "big"))
                before = snapshot(self.game)
                self.assertEqual(noteskin.manifest(self.game, layout),
                                 {key: f"noteskin/{layout}/{key}" for key in sheets})
                self.assertEqual(before, snapshot(self.game))
                path.write_bytes(b"unrecognized sheet")
                self.assertFalse(noteskin.manifest(self.game, layout))

    def test_mp4_download_names(self):
        def name(title, artist=""):
            return manager.mp4_filename(dict(path="Songs/Pack/Folder", artist=artist, title=title))

        self.assertEqual(name("Test Song", "Demo"), "Demo - Test Song.mp4")
        self.assertEqual(name("夜空", "  "), "夜空.mp4")
        self.assertEqual(name('...a:b?*<>|"\\c\r\n\t🎵... ', "A/B"), "A B - a b c 🎵.mp4")
        self.assertEqual(name("../..."), "Folder.mp4")
        self.assertEqual(name("NUL"), "_NUL.mp4")
        self.assertEqual(name("lpt1.live"), "_lpt1.live.mp4")
        long_name = name("星" * 150, "ä" * 300)
        self.assertLessEqual(len(long_name.encode()), 205)
        self.assertIn(" - 星", long_name)
        self.assertTrue(long_name.endswith("星.mp4"))

    def test_only_matching_names_add_the_pack_and_if_needed_folder(self):
        song = dict(id="1", artist="Demo", title="Test Song", pack="Pack A", path="Songs/Pack A/Remix")
        other = dict(song, id="2", pack="Pack B", title="Test:Song?", path="Songs/Pack B/Test")
        same_pack = dict(song, id="3", path="Songs/Pack A/Single")
        self.assertEqual(manager.mp4_filename(song, [song]), "Demo - Test Song.mp4")
        self.assertEqual(manager.mp4_filename(song, [song, other]), "Demo - Test Song [Pack A].mp4")
        self.assertEqual(manager.mp4_filename(song, [song, other, same_pack]),
                         "Demo - Test Song [Pack A - Remix].mp4")
        twin = dict(song, id="4", path="Songs/Pack A/ remix")
        self.assertEqual(manager.mp4_filename(song, [song, twin]), "Demo - Test Song [Pack A #2].mp4")
        self.assertEqual(manager.mp4_filename(twin, [twin, song]), "Demo - Test Song [Pack A #1].mp4")

    def test_mp4_download_belongs_to_preparation_even_with_a_shared_cache_file(self):
        other = self.folder.parent / "Second"
        other.mkdir()
        (other / "song.sm").write_text("#TITLE:夜空 100%?;\n#ARTIST:가수/歌手;\n#NOTES:0000;\n")
        app = manager.Manager(self.game, self.cache, True)
        with app.scan_lock:
            songs = list(app.catalog.items.values())
        movie = self.cache / "cut-test.mp4"
        movie.write_bytes(b"verified cut")
        key = app.media.register(movie)
        cuts = {}
        with mock.patch.object(app.media, "render", return_value=dict(clip=key)):
            for song in songs:
                cuts[song["title"]] = app.command("render", dict(song=song["id"], stamp=song["stamp"],
                                                             key=key, start=0, end=1, fade=False))
        self.assertNotEqual(cuts["Demo"]["ref"], cuts["夜空 100%?"]["ref"])
        server = manager.serve(app)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = server.origin + server.prefix
        for title, expected in (("Demo", "Test - Demo.mp4"), ("夜空 100%?", "가수 歌手 - 夜空 100%.mp4")):
            cut = cuts[title]
            self.assertEqual(cut["download"], expected)
            with urllib.request.urlopen(url + "export/" + cut["ref"]) as reply:
                self.assertEqual(reply.headers.get_filename(), expected)
                self.assertEqual(reply.headers.get_content_type(), "video/mp4")
                self.assertEqual(reply.read(), movie.read_bytes())
        with urllib.request.urlopen(url + "media/" + key) as reply:
            self.assertIsNone(reply.headers.get("Content-Disposition"))
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url + "export/" + "0" * 32)
        self.assertEqual(error.exception.code, 404)

    def test_read_only_and_http(self):
        app = manager.Manager(self.game, self.cache, True)
        with app.scan_lock:
            song = next(iter(app.catalog.items.values()))
        with self.assertRaisesRegex(ValueError, "read-only"):
            app.command("install", dict(song=song["id"], confirm=True))
        server = manager.serve(app)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = server.origin + server.prefix
        with urllib.request.urlopen(url) as reply:
            self.assertEqual(reply.headers["Referrer-Policy"], "no-referrer")
            self.assertIn("frame-src 'self' https://www.youtube-nocookie.com/embed/;",
                          reply.headers["Content-Security-Policy"])
        with urllib.request.urlopen(url + "smeditor/app/index.html") as reply:
            self.assertNotIn("youtube", reply.headers["Content-Security-Policy"])
        with urllib.request.urlopen(url + "library") as reply:
            self.assertEqual(json.load(reply)["count"], 1)
        for script, marker in (("app.js", b"function createChartPreview"), ("dance-worker.js", b"Footnotes.prepare")):
            with urllib.request.urlopen(url + script) as reply:
                self.assertEqual(reply.headers.get_content_type(), "text/javascript")
                source = reply.read()
                self.assertIn(marker, source)
                self.assertIn(b"function chartTiming", source)
        with urllib.request.urlopen(url + "noteskin/dance") as reply:
            self.assertEqual(json.load(reply), {})
        receptor = self.game / "NoteSkins/dance/default/_receptor (doubleres).png"
        receptor.parent.mkdir(parents=True)
        source = manager.WEB / "smeditor/assets/base-D9F4mYP2.png"
        # A valid PNG of the wrong dimensions and arbitrary keys are rejected.
        shutil.copyfile(source, receptor)
        for path in ("noteskin/dance/receptor", "noteskin/pump/unknown", "noteskin/other/arrow"):
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(url + path)
            self.assertEqual(error.exception.code, 404)
        valid = manager.WEB / "smeditor/assets/downLeftReceptor-YoMKTGDP.png"
        shutil.copyfile(valid, receptor)
        with urllib.request.urlopen(url + "noteskin/dance/receptor") as reply:
            self.assertEqual(reply.headers.get_content_type(), "image/png")
            self.assertEqual(reply.read(), valid.read_bytes())
        receptor.unlink()
        receptor.symlink_to(valid)
        self.assertIsNone(noteskin.texture(self.game, "dance", "receptor"))
        with urllib.request.urlopen(url + "clap.ogg") as reply:
            self.assertEqual(reply.headers.get_content_type(), "audio/ogg")
            self.assertEqual(hashlib.sha256(reply.read()).hexdigest(),
                             "4a919e47575c18044d90a8621e689ecdd29fc1b7bb5383286581e52bc0789fdd")
        # A partial upgrade must still serve working tab controls.
        partial = self.cache / "partial"
        partial.mkdir()
        shutil.copyfile(manager.WEB / "app.js", partial / "app.js")
        with mock.patch.object(manager, "WEB", partial), urllib.request.urlopen(url + "app.js") as reply:
            source = reply.read()
            self.assertIn(b'$("chartTab").onclick', source)
            self.assertNotIn(b"function createChartPreview", source)
        for req in [urllib.request.Request(server.origin),
                    urllib.request.Request(url+"library", headers={"Host":"example.com"}),
                    urllib.request.Request(url+"rescan", data=b"{}")]:
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(req)
            self.assertEqual(err.exception.code, 403)
        key = app.media.register(self.folder / "track.wav")
        req = urllib.request.Request(url + "media/" + key, headers={"Range": "bytes=1-2"})
        with urllib.request.urlopen(req) as reply:
            self.assertEqual((reply.status, reply.read()), (206, b"ou"))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_full_local_video_and_undo_without_encoding(self):
        # An upload loses its filename extension. Use stream metadata and keep
        # the last fraction of a second even though the trim controls use tenths.
        file = self.cache / "local.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=160x90:r=25:d=1.24", "-c:v", "libx264", file], check=True)
        app = manager.Manager(self.game, self.cache, False)
        with app.scan_lock:
            song = next(iter(app.catalog.items.values()))
        before = snapshot(self.folder)
        data = dict(song=song["id"], stamp=song["stamp"], source="local.mp4")
        with mock.patch("media.run", wraps=media.run) as run:
            original = file.read_bytes()
            source = app.upload(io.BytesIO(original), len(original))
            self.assertEqual(source["direct"], "copy")
            clip = app.command("prepare-local", dict(data, key=source["key"]))
            self.assertEqual(clip["clip"], source["key"])
            self.assertFalse(any("-c:v" in call.args[0] for call in run.call_args_list))
        updated = app.command("install", dict(data, confirm=True, ref=clip["ref"]))
        self.assertEqual((self.folder / updated["video"]).read_bytes(), original)
        details = install.latest(app.catalog, updated)[1]["details"]
        self.assertEqual((details["start"], details["end"], details["fade"]), (0, 1.24, False))
        restored = app.command("undo", dict(data, confirm=True, stamp=updated["stamp"]))
        self.assertEqual(snapshot(self.folder), before)
        data["stamp"] = restored["stamp"]
        with self.assertRaisesRegex(ValueError, "Select a local video"):
            app.command("prepare-local", dict(data, key=app.media.register(file)))
        app.media.resolve(source["key"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed or expired"):
            app.command("prepare-local", dict(data, key=source["key"]))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_local_audio_removal_preserves_every_video_packet(self):
        def video_hash(file):
            return subprocess.check_output(["ffmpeg", "-v", "error", "-i", file, "-map", "0:v:0",
                                            "-c:v", "copy", "-f", "hash", "-hash", "sha256", "-"])

        video = self.folder / "pack.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=24:d=1",
                        "-f", "lavfi", "-i", "anullsrc=r=8000:d=1", "-c:v", "libx264", "-c:a", "aac", video],
                       check=True)
        app = manager.Manager(self.game, self.cache, False)
        with app.scan_lock:
            song = next(iter(app.catalog.items.values()))
        data = dict(song=song["id"], stamp=song["stamp"])
        with mock.patch("media.run", wraps=media.run) as run:
            source = app.command("local", dict(data, index=0))
            self.assertEqual(source["direct"], "remux")
            clip = app.command("prepare-local", dict(data, key=source["key"]))
            commands = [c.args[0] for c in run.call_args_list if "-c:v" in c.args[0]]
            self.assertEqual([c[c.index("-c:v")+1] for c in commands], ["copy"])
        result = app.media.resolve(clip["clip"])
        self.assertTrue(media.probe(video)["audio"])
        self.assertFalse(media.probe(result)["audio"])
        self.assertEqual(video_hash(video), video_hash(result))
        self.assertIsNone(app.media.source(video)["direct"])
        with self.assertRaisesRegex(ValueError, "song changed"):
            app.command("prepare-local", dict(data, key=source["key"], stamp="old"))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_real_thumbnail_and_cut(self):
        video = self.folder / "clip.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30",
                        "-f", "lavfi", "-i", "sine=frequency=500", "-t", "3", "-c:v", "libx264",
                        "-c:a", "aac", video], check=True)
        app = media.Media(self.cache)
        first = app.thumbnail(video)
        self.assertEqual(first.read_bytes()[:2], b"\xff\xd8")
        with mock.patch("media.run", side_effect=AssertionError("cache missed")):
            self.assertEqual(app.thumbnail(video), first)
        video.touch()
        self.assertNotEqual(app.thumbnail(video), first)
        key = app.source(video)["key"]
        for interval in [(-1, 1), (1, 1), (1, 5), (float("nan"), 2)]:
            with self.assertRaises(ValueError):
                media.trim(*interval, 3)
        data = app.render(key, 0.4, 2.1, True)
        meta = media.probe(app.resolve(data["clip"]))
        self.assertAlmostEqual(meta["duration"], 1.7, delta=0.05)
        self.assertEqual((meta["codec"],meta["pix"],meta["audio"]), ("h264", "yuv420p", False))


if __name__ == "__main__":
    unittest.main()

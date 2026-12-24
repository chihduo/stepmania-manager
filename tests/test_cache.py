"""Startup, refresh, and write-through checks against disposable game folders."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest import mock

import catalog
import install
import manager


class StartupCache(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.game = self.root / "Game"
        self.song = self.game / "Songs" / "Pack A" / "Song"
        self.song.mkdir(parents=True)
        self.chart = self.song / "chart.sm"
        self.chart.write_text("#TITLE:Original;\n#MUSIC:track.ogg;\n#BGCHANGES:;\n#NOTES:0000;")
        (self.song / "track.ogg").touch()
        self.log = self.song.parent / "mv-backgrounds.log"
        self.log.write_text("Song | movie | source link\n")

    def load(self):
        return catalog.Catalog(self.game, self.cache)

    def seed(self):
        library = self.load()
        library.scan()
        self.assertEqual(library.info["errors"], [])
        return library

    def test_restore_without_visiting_songs_and_reconcile_both_roots(self):
        other = self.game / "Songs 2" / "PACK a" / "song"
        shutil.copytree(self.song, other)
        library = self.seed()
        with mock.patch("catalog.os.scandir", side_effect=AssertionError("visited a folder")), \
                mock.patch("catalog.read_chart", side_effect=AssertionError("read a chart")):
            restored = self.load()
        self.assertEqual(list(restored.items.values()), list(library.items.values()))
        first, second = restored.items.values()
        self.assertEqual(first["history"], "source link")
        self.assertEqual(first["block"], catalog.DUPLICATE)
        self.assertEqual(second["block"], catalog.DUPLICATE)
        other.rename(other.with_name("Renamed"))
        self.log.write_text("Song | movie | updated\n")
        self.chart.write_text(self.chart.read_text().replace("Original", "Modified"))
        added = self.game / "Songs 2" / "New Pack" / "Added"
        shutil.copytree(self.song, added)
        restored.scan()
        first = restored.items[first["id"]]
        self.assertEqual((first["title"], first["block"], first["history"]), ("Modified", "", "updated"))
        self.assertNotIn(second["id"], restored.items)
        self.assertEqual(len(restored.items), 3)
        shutil.rmtree(added)
        restored.scan()
        self.assertEqual(len(restored.items), 2)
        self.assertEqual(self.load().items, restored.items)
        # An empty library is also a valid snapshot, even with older cached rows.
        shutil.rmtree(self.game)
        self.game.mkdir()
        (self.game / "Songs").mkdir()
        restored.scan()
        self.assertEqual(self.load().items, {})
        self.assertTrue(self.load().revision)

    def test_update_reuses_the_snapshot_until_manual_rescan(self):
        saved = self.seed()
        shutil.copytree(self.song, self.game / "Songs 2" / "New pack" / "New song")
        with mock.patch.object(catalog, "subdirs", wraps=catalog.subdirs) as walk:
            app = manager.Manager(self.game, self.cache, False, after_update=True)
            with app.scan_lock:
                restored = app.list_songs()
            walk.assert_not_called()
        self.assertFalse(restored["scanning"])
        self.assertEqual(restored["songs"], list(saved.items.values()))
        app.command("rescan", {})
        with app.scan_lock:
            self.assertEqual(app.list_songs()["count"], 2)
        self.assertEqual(self.load().items, app.catalog.items)

    def test_update_rechecks_old_sequence_blocks_and_reuses_other_charts(self):
        self.chart.write_text(self.chart.read_text().replace("BGCHANGES:;", "BGCHANGES:0=a.avi,64=end.png;"))
        other = self.game / "Songs" / "Pack B" / "Other"
        shutil.copytree(self.song, other)
        saved = self.seed()
        legacy = "Expected one background cue. Studio protects background sequences."
        with closing(sqlite3.connect(saved.db)) as db, db:
            song = next(s for s in saved.items.values() if s["pack"] == "Pack A")
            db.execute("UPDATE songs SET data=? WHERE path=?", (json.dumps(dict(song, block=legacy)), str(self.song)))
        with mock.patch("catalog.read_chart", wraps=catalog.read_chart) as read:
            app = manager.Manager(self.game, self.cache, False, after_update=True)
            with app.scan_lock:
                self.assertEqual(app.catalog.items, saved.items)
            read.assert_called_once_with(self.chart)
        self.assertEqual(self.load().items, saved.items)

    def test_update_rechecks_cached_refusals_without_using_the_error_text(self):
        self.chart.write_text(self.chart.read_text().replace(
            "BGCHANGES:;", "BGCHANGES:0=movie.avi=1=0=0=1=Centered====;"))
        saved = self.seed()
        song = next(iter(saved.items.values()))
        self.assertEqual(song["block"], "")
        for reason in ("The background uses a second file or custom visual settings.",
                       "This background has a second file or an unsupported effect, color or transition.",
                       "Multiple movie cues. Studio cannot choose which one to replace.",
                       "Studio cannot install a background for .sma songs."):
            with self.subTest(reason=reason):
                with closing(sqlite3.connect(saved.db)) as db, db:
                    db.execute("UPDATE songs SET data=? WHERE path=?",
                               (json.dumps(dict(song, block=reason)), str(self.song)))
                app = manager.Manager(self.game, self.cache, False, after_update=True)
                with app.scan_lock:
                    self.assertEqual(app.catalog.items, saved.items)
                self.assertEqual(self.load().items, saved.items)

    def test_update_accepts_an_empty_snapshot(self):
        self.chart.unlink()
        self.assertFalse(self.seed().items)
        with mock.patch.object(manager.Manager, "start_scan") as scan:
            app = manager.Manager(self.game, self.cache, False, after_update=True)
            scan.assert_not_called()
        self.assertEqual(app.list_songs()["songs"], [])

    def test_update_falls_back_to_scanning_without_a_complete_compatible_snapshot(self):
        for damage in (None, "UPDATE snapshots SET version='old'", "DELETE FROM members",
                       "UPDATE songs SET data='{}'", "UPDATE songs SET data='null'"):
            with self.subTest(damage=damage):
                if damage:
                    with closing(sqlite3.connect(self.cache / "library.sqlite")) as db, db:
                        db.execute(damage)
                self.assertFalse(self.load().revision)
                app = manager.Manager(self.game, self.cache, False, after_update=True)
                with app.scan_lock:
                    self.assertEqual(app.list_songs()["count"], 1)
                    self.assertEqual(app.list_songs()["errors"], [])
                self.assertEqual(self.load().items, app.catalog.items)

    def test_foreign_version_missing_and_malformed_cache(self):
        library = self.seed()
        other = self.root / "Other game"
        other.mkdir()
        self.assertFalse(catalog.Catalog(other, self.cache).revision)
        with mock.patch.object(catalog, "CACHE_VERSION", "other"):
            self.assertFalse(self.load().revision)
        for damage in ("DELETE FROM members", "UPDATE songs SET data='{}'",
                       "UPDATE songs SET data='{'", "UPDATE members SET path='/tmp/escape'"):
            with self.subTest(damage=damage):
                with closing(sqlite3.connect(library.db)) as db, db:
                    db.execute(damage)
                self.assertFalse(self.load().revision)
                self.assertEqual(self.seed().items, library.items)
                self.assertEqual(self.load().items, library.items)
        library.db.write_bytes(b"not a sqlite database")
        live = self.load()
        live.scan()
        self.assertEqual(live.items, library.items)
        self.assertIn("cache", live.info["errors"][0].lower())

    def test_failed_refresh_does_not_publish_an_incomplete_snapshot(self):
        library = self.seed()
        before = library.items
        self.chart.write_text(self.chart.read_text().replace("Original", "Modified"))
        (self.game / "Songs").rename(self.game / "Offline")
        library.scan()
        self.assertIn("unavailable", library.info["errors"][0])
        self.assertEqual(self.load().items, before)
        self.assertEqual(library.items, before)
        (self.game / "Offline").rename(self.game / "Songs")
        with mock.patch("catalog.subdirs", side_effect=PermissionError("unavailable")):
            library.scan()
        self.assertIn("unavailable", library.info["errors"][0])
        self.assertEqual(self.load().items, before)
        self.assertEqual(library.items, before)
        with mock.patch("catalog.listing", side_effect=PermissionError("busy")):
            library.scan()
        self.assertIn("busy", library.info["errors"][0])
        self.assertEqual(self.load().items, before)
        self.assertEqual(library.items, before)
        shutil.copytree(self.song, self.song.with_name("Second"))
        # SQLite must roll back both the changed row and membership on failure.
        with mock.patch.object(library, "_publish", side_effect=sqlite3.OperationalError("full")):
            library.scan()
        self.assertEqual(next(iter(library.items.values()))["title"], "Modified")
        self.assertEqual(len(library.items), 2)
        self.assertIn("full", library.info["errors"][0])
        self.assertEqual(self.load().items, before)
        library.scan()
        self.assertEqual(self.load().items, library.items)

    def test_install_during_a_slow_refresh_and_undo_persist_immediately(self):
        initial = self.seed()
        before = next(iter(initial.items.values()))
        new = self.game / "Songs 2" / "Added" / "Second"
        shutil.copytree(self.song, new)
        visited, release = threading.Event(), threading.Event()
        scan = catalog.Catalog._scan

        def hold_after_read(library, db):
            result = scan(library, db)
            visited.set()
            if not release.wait(6):
                raise TimeoutError("A write was blocked by the directory scan")
            return result

        with mock.patch.object(catalog.Catalog, "_scan", hold_after_read):
            app = manager.Manager(self.game, self.cache, False)
            try:
                self.assertTrue(visited.wait(3))
                saved = app.list_songs()
                self.assertTrue(saved["scanning"])
                self.assertEqual(saved["songs"], [before])
                self.assertNotIn("songs", app.list_songs(status_only=True))
                clip = self.cache / "clip.mp4"
                clip.write_bytes(b"local file")
                app.clips["cut"] = manager.PreparedClip(before["id"], before["stamp"], app.media.register(clip), {})
                updated = app.command("install", dict(confirm=True, song=before["id"], stamp=before["stamp"], ref="cut"))
                self.assertTrue(app.scan_lock.locked())
                self.assertEqual(self.load().items, {updated["id"]: updated})
            finally:
                release.set()
                with app.scan_lock:
                    pass
        self.assertFalse(app.list_songs()["errors"])
        self.assertEqual(len(app.catalog.items), 2)
        self.assertEqual(app.catalog.items[updated["id"]], updated)
        self.assertEqual(self.load().items, app.catalog.items)
        with self.assertRaisesRegex(ValueError, "changed"):
            app.command("local", dict(song=before["id"], stamp=before["stamp"], index=0))
        undone = app.command("undo", dict(confirm=True, song=updated["id"], stamp=updated["stamp"]))
        self.assertFalse(undone["movies"])
        self.assertEqual(self.load().items[undone["id"]], undone)

    def test_undo_checks_for_new_charts_before_removing_a_cached_movie(self):
        library = self.seed()
        clip = self.cache / "clip.mp4"
        clip.write_bytes(b"local file")
        saved = install.install(library, next(iter(library.items.values())), clip, {})
        (self.song / "another.sm").write_bytes(self.chart.read_bytes())
        restored = self.load()
        with self.assertRaisesRegex(ValueError, "Another chart"):
            install.undo(restored, restored.items[saved["id"]])
        self.assertTrue((self.song / saved["video"]).is_file())

    def test_old_snapshot_cannot_bypass_a_new_duplicate_or_relinked_folder(self):
        before = self.seed()
        song = next(iter(before.items.values()))
        other = self.game / "Songs 2" / "PACK A" / "sOng"
        shutil.copytree(self.song, other)
        with self.assertRaisesRegex(ValueError, "Both roots"):
            self.load().fresh(song)
        self.song.rename(self.root / "Moved")
        self.song.symlink_to(self.root / "Moved", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "linked"):
            self.load().folder(song)

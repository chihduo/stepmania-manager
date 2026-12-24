"""Chart previews use only the selected song's local files."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import steps


class ChartTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.song = {"charts": ["A.ssc", "B.sm", "C.dwi"], "music": "main.mp3"}
        self.media = Mock()
        self.media.music.return_value = {"duration": 42, "audio": "token"}
        (self.folder / "main.mp3").touch()
        (self.folder / "mix.ogg").touch()
        (self.folder / "C.dwi").touch()
        (self.folder / "A.ssc").write_text("""
#MUSIC:main.mp3;
#BPMS:0=100;
#STOPS:1=30;
#OFFSET:-0.25;
#NOTEDATA:;
#STEPSTYPE:dance-single;
#DIFFICULTY:Easy;
#METER:2;
#NOTES:
0000
2000
0100
0000
, // measure 2
3000
0010;
#NOTEDATA:;
#STEPSTYPE:pump-double;
#CHARTNAME:Mix;
#MUSIC:MIX.OGG;
#OFFSET:0.5;
#BPMS:0=120,4=60;
#NOTES2:1000000000
0000000001;
#NOTEDATA:;
#STEPSTYPE:dance-couple;
#NOTES:10000000;
""")
        (self.folder / "B.sm").write_text(r"""
#BPMS:0=90;
#NOTES:dance-double:Edit\: A:Hard:8:0,0,0,0,0:
00000001[1]
40000000
30000000
MLF00000;
""")

    def load(self, key):
        return steps.preview(self.folder, self.song, key, self.media)

    def test_solo_only_sm_keeps_all_six_columns(self):
        self.song["charts"] = ["Solo.sm"]
        (self.folder / "Solo.sm").write_text('''
#BPMS:0=124;
#NOTES:dance-solo::Hard:14:0,0,0,0,0:
M0000M
110010
001001
000200
000000
000300
000010
000001;
''')
        choice, = steps.choices(self.folder, self.song)
        self.assertEqual((choice["layout"], choice["difficulty"], choice["meter"]),
                         ("dance-solo", "Hard", "14"))
        chart = self.load(choice["key"])
        self.assertEqual([n["col"] for n in chart["notes"]], [0, 5, 0, 1, 4, 2, 5, 3, 4, 5])
        self.assertEqual(chart["notes"][7], dict(beat=1.5, type="Hold", col=3, hold=1))
        self.assertNotIn("autogen", chart)

    def test_unsupported_layout_names_the_file_and_layout(self):
        self.song["charts"] = ["Other.sm"]
        (self.folder / "Other.sm").write_text("#NOTES:dance-couple::Easy:1::10000000;")
        with self.assertRaisesRegex(ValueError, r"Other\.sm.*dance-couple"):
            steps.choices(self.folder, self.song)

    def test_alternates_and_split_timing(self):
        options = steps.choices(self.folder, self.song)
        self.assertEqual([o["key"] for o in options], ["0/0", "0/1", "1/0"])
        self.assertEqual(options[1]["description"], "Mix")
        self.assertEqual(options[2]["description"], "Edit: A")
        easy = self.load("0/0")
        self.assertEqual(easy["points"][0]["hit"], .25)
        self.assertEqual(easy["points"][1]["after"], 30.85)
        self.assertEqual(easy["notes"][0], dict(beat=1, col=0, type="Hold", hold=3))
        self.media.music.assert_called_with(self.folder / "main.mp3")
        double = self.load("0/1")
        self.assertEqual(double["notes"][-1]["col"], 9)
        self.assertEqual(double["points"][1]["hit"], 1.5)
        self.media.music.assert_called_with(self.folder / "mix.ogg")
        sm = self.load("1/0")
        self.assertEqual([n["type"] for n in sm["notes"]], ["Tap", "Roll", "Mine", "Lift"])
        self.assertEqual(sm["notes"][1]["hold"], 1)

    # Expected lanes below come from StepMania's LoadTransformedSlidingWindow
    # and RemoveStretch at 48 rows per beat. Each -1 is an omitted note.
    def test_pump_single_autogen_keeps_source_and_split_timing(self):
        source = self.folder / "A.ssc"
        source.write_text(source.read_text() + """
#NOTEDATA:;
#STEPSTYPE:pump-single;
#MUSIC:MIX.OGG;
#OFFSET:-0.5;
#BPMS:0=140,2=160;
#STOPS:1=0.25;
#NOTES:
20000
00001
00001
30000
01000
00004
00100
00003;
""")
        before = source.read_bytes()
        generated = self.load("0/3")
        self.assertEqual(generated["layout"], "pump-single")
        self.assertEqual([n["col"] for n in generated["notes"]], [0, 4, 4, 1, 4, 2])
        self.assertEqual(generated["autogen"]["dance-single"], [0, 1, 1, 1, 1, 2])
        self.assertEqual(generated["autogen"]["dance-double"], [0, 4, 4, 1, 4, 2])
        self.assertEqual(generated["notes"][0]["hold"], 1.5)
        self.assertEqual(generated["notes"][4], dict(beat=2.5, type="Roll", col=4, hold=1))
        self.assertEqual(generated["points"][0]["hit"], .5)
        self.assertEqual(generated["points"][2]["bpm"], 160)
        self.media.music.assert_called_with(self.folder / "mix.ogg")
        self.assertNotIn("autogen", self.load("0/0"))
        self.assertEqual(source.read_bytes(), before)

    def test_autogen_collisions_and_hidden_steps(self):
        points = steps.timeline(dict(BPMS="0=120"))
        def lanes(data, timing=points):
            raw = steps.read_notes(data, 5, timing, include_hidden=True)
            return steps.autogen_columns(raw, 5, 4)

        # A free lane can change owners after exactly one beat.
        self.assertEqual(lanes("11111 00001 00001 00001 00001 00001 00001 00001"),
                         [0, 1, 2, 3, -1, -1, 0, 0, 0, 0, 0, 0])
        self.assertEqual(lanes("10002 00000 00003 00001"), [-1, 0, 0])
        rest = " 00001 01000 00010 00100 00001 01000 00010"
        self.assertEqual(lanes("10000" + rest), [0, 1, 2, 3, 2, 1, 2, 3])
        self.assertEqual(lanes("F0000" + rest), [1, 2, 3, 2, 1, 2, 3])
        for kind in ("FAKES", "WARPS"):
            timing = steps.timeline({"BPMS": "0=120", kind: "0=0.5"})
            self.assertEqual(lanes("10000" + rest, timing), [1, 2, 3, 2, 1, 2, 3])

    def test_ddr_double_defers_shift_across_hold(self):
        data = "10000,10000,10000,20000,01000 30000,10000,10000"
        notes = steps.read_notes(data, 5, steps.timeline(dict(BPMS="0=120")))
        self.assertEqual(steps.autogen_columns(notes, 5, 8), [0, 0, 0, 0, 1, 1, 1])

    def test_pump_double_removes_only_wide_double_taps(self):
        (self.folder / "B.sm").write_text("""#BPMS:0=120;
#NOTES:pump-double:Stretch:Hard:10:0,0,0,0,0:
1000000100
0100100000
0010010000
0001001000
,
1000000200
0000000300
ML00000000
0000001000;
""")
        generated = self.load("1/0")
        self.assertEqual(generated["autogen"]["dance-single"][:8], [0, 3, 1, 0, 2, 1, 3, 2])
        self.assertEqual(generated["autogen"]["dance-double"],
                         [0, -1, 1, 4, 2, -1, 3, 6, 0, 7, 0, 1, 6])
        self.assertEqual(generated["notes"][9]["hold"], 1)

    def test_freezes_warps_and_fakes(self):
        points = steps.timeline(dict(OFFSET="0.5", BPMS="0=120,4=60", STOPS="1=1",
                                     DELAYS="1=0.25", WARPS="2=2", FAKES="5=1"))
        self.assertEqual([p["hit"] for p in points], [-.5, .25, 1.75, 1.75, 2.75, 3.75])
        self.assertEqual(points[1]["after"], 1.25)
        data = "1000 0100 0010 0001, 1000 0100 0010 0001"
        notes = steps.read_notes(data, 4, points)
        self.assertEqual([n["beat"] for n in notes], [0, 1, 4, 6, 7])

    def test_invalid_timing_and_orphan_holds(self):
        for invalid in ("0=NaN", "0=-90", "0=0", "0=inf", ""):
            with self.assertRaises(ValueError):
                steps.timeline({"BPMS": invalid})
        points = steps.timeline({"BPMS": "0=120"})
        self.assertEqual(steps.read_notes("3000 0200 0010", 4, points),
                         [dict(beat=128/48, col=2, type="Tap")])
        with self.assertRaises(ValueError):
            steps.read_notes("0000 0000", 4, points)

    def test_no_path_from_client_or_simfile(self):
        for key in ("../main.mp3", "-1/0", "0/2", "0/99"):
            with self.assertRaises(ValueError):
                self.load(key)
        path = self.folder / "A.ssc"
        path.write_text(path.read_text().replace("main.mp3", "../main.mp3"))
        self.assertIn("music_error", self.load("0/0"))
        self.media.music.assert_not_called()
        path.unlink()
        path.symlink_to(self.folder / "B.sm")
        with self.assertRaises(ValueError):
            self.load("0/0")

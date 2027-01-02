# -*- coding: utf-8 -*-
import sys
import unittest
import tempfile
import struct
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import convert_to_midi as c


class Cps1FormatCompatibilityTests(unittest.TestCase):
    def test_v1_table_layout_and_little_endian_sequence_pointer(self):
        data = bytearray(b"\xff" * 0x100)
        data[0x20] = 0x04
        data[0x23:0x25] = (0x40).to_bytes(2, "little")
        table, count, instrument = c.resolve_table_layout(bytes(data), 0x20, "CPS1_V1.00")
        self.assertEqual(table, 0x23)
        self.assertEqual(count, 4)
        self.assertEqual(instrument, 0x2d)

    def test_v5_table_layout(self):
        data = bytearray(b"\xff" * 0x200)
        data[0x20:0x22] = (0x100).to_bytes(2, "big")
        data[0x122] = 0x08
        data[0x123] = 0x7F
        table, count, instrument = c.resolve_table_layout(bytes(data), 0x20, "CPS1_V5.00")
        self.assertEqual(instrument, 0x22)
        self.assertEqual(table, 0x124)
        self.assertEqual(count, 8)

    def test_v502_table_layout(self):
        data = bytearray(b"\xff" * 0x200)
        data[0x20:0x22] = (0x100).to_bytes(2, "big")
        data[0x122:0x124] = (0x0009).to_bytes(2, "big")
        data[0x124] = 0x7F
        table, count, instrument = c.resolve_table_layout(bytes(data), 0x20, "CPS1_V5.02")
        self.assertEqual(instrument, 0x22)
        self.assertEqual(table, 0x126)
        self.assertEqual(count, 9)

    def test_v2_and_v5_instruments_use_their_32_byte_layout(self):
        for version in ("CPS1_V2.00", "CPS1_V5.00", "CPS1_V5.02"):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as temp:
                data = bytearray(0x1200)
                if version == "CPS1_V2.00":
                    data[1:3] = (0x100).to_bytes(2, "big")
                    offset, volume_offset, parameter_offset = 0x100, 12, 16
                else:
                    data[0:2] = (0x1000).to_bytes(2, "big")
                    offset, volume_offset, parameter_offset = 2, 28, 12
                instrument = bytearray(32)
                instrument[7] = 7
                instrument[8:12] = bytes((1, 2, 3, 4))
                instrument[volume_offset:volume_offset + 4] = bytes((0, 10, 20, 30))
                instrument[parameter_offset:parameter_offset + 16] = bytes(range(16))
                data[offset:offset + 32] = instrument
                vm5 = Path(temp) / "voices.vm5"
                opm = Path(temp) / "voices.opm"
                c.write_vm5_library(bytes(data), 0, vm5, version, {0})
                c.write_opm_library(bytes(data), 0, "test", opm, version, {0})
                record = vm5.read_bytes()[8:]
                self.assertEqual(record[26] & 7, 2)
                self.assertEqual(
                    [record[27 + i * 7 + 3] >> 2 for i in range(4)],
                    [0, 20, 10, 30],
                )
                lines = opm.read_text().splitlines()
                self.assertIn("CH: 64 0 7 0 0 120 0", lines)
                self.assertEqual(
                    [int(line.split()[6]) for line in lines if line.startswith(("M1:", "M2:", "C1:", "C2:"))],
                    [0, 10, 20, 30],
                )

    def test_v5_sequence_track_pointer_is_relative_to_sequence_start(self):
        data = bytearray(b"\xff" * 0x180)
        start = 0x100
        data[start] = 0x00
        data[start + 1:start + 3] = (0x20).to_bytes(2, "big")
        for index in range(1, 12):
            data[start + 1 + index * 2:start + 3 + index * 2] = b"\x00\x00"
        data[start + 0x20] = 0x17
        tracks, tempos = c.decode_sequence(
            bytes(data), start, "V5 Test", {}, "CPS1_V5.00"
        )
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].channel, 0)
        self.assertEqual(tempos, [])

    def test_v5_loop_always_is_relative(self):
        data = bytearray(bytes((0x16, 0x00, 0x00)) + b"\xff" * 16)
        self.assertTrue(c.track_uses_forever_loop(bytes(data), 0, "CPS1_V5.00", 0))

    def test_used_pcm_programs_resolve_to_sample_indices(self):
        samples = {0: b"\x00", 1: b"\x01", 2: b"\x02", 10: b"\x0a"}
        pcm_notes = {1: 24, 2: 25, 7: 26, 11: 27}
        used = c.used_pcm_sample_indices(samples, pcm_notes, {2, 11})
        self.assertEqual(used, {1, 10})

    def test_used_fm_programs_follow_notes_and_ignore_pcm(self):
        track = c.Track("FM", 0)
        track.add(0, 2, b"\x90\x3c\x7f")
        track.add(3, 1, b"\xc0\x09")
        track.add(6, 1, b"\xc0\x17")
        track.add(6, 2, b"\x90\x3e\x7f")
        track.add(9, 1, b"\xc0\x21")
        pcm = c.Track("PCM", 9)
        pcm.add(0, 1, b"\xc9\x07")
        pcm.add(0, 2, b"\x99\x18\x7f")
        self.assertEqual(c.used_fm_programs([track, pcm]), {0, 23})

    def test_vm5_algorithm_table(self):
        # VM5 algorithm and YM2151 register index + 1 (M1, M2, C1, C2) per operator.
        table = (
            (4, [1, 3, 2, 4]), (6, [1, 3, 2, 4]), (4, [0, 3, 2, 4]),             (4, [1, 1, 3, 4]),
            (5, [1, 3, 2, 4]), (5, [1, 2, 1, 3]),             (0, [1, 2, 0, 0]), (2, [1, 3, 2, 4]),
        )
        for algorithm, (vm5_algorithm, order) in enumerate(table):
            for feedback in (0, 5):
                with self.subTest(algorithm=algorithm, feedback=feedback):
                    instrument = bytearray(40)
                    instrument[5] = algorithm | feedback << 3
                    instrument[20:24] = bytes((1, 2, 3, 4))
                    record = c.convert_cps1_fm_instrument(bytes(instrument), 23)
                    self.assertEqual(record[26] & 7, vm5_algorithm)
                    self.assertEqual([record[27 + i * 7 + 5] >> 4 for i in range(4)], order)
                    # Feedback follows M1, including its copy in algorithm 5.
                    expected_feedback = [
                        c.vm5_feedback(feedback) if op == 1 else 0 for op in order
                    ]
                    if algorithm == 3:
                        expected_feedback[0] = feedback
                    self.assertEqual(
                        [record[27 + i * 7 + 6] & 7 for i in range(4)],
                        expected_feedback,
                    )
                    name = record[2:18].split(b"\x00", 1)[0].decode("ascii")
                    self.assertEqual(name, "@023" if algorithm in (0, 4, 7) else "@023 *")
                    self.assertEqual(tuple(record[19:22]), (124, 2, 23))

    def test_vm5_algorithms_2_3_5_and_6_split_uses_two_program_banks(self):
        for algorithm, primary_algorithm, primary_order in (
            (2, 4, [0, 3, 2, 4]),
            (3, 4, [1, 1, 3, 4]),
            (5, 5, [1, 2, 1, 3]),
            (6, 0, [1, 2, 0, 0]),
        ):
            with self.subTest(algorithm=algorithm):
                instrument = bytearray(40)
                instrument[5] = algorithm | (3 << 3)
                instrument[20:24] = bytes((0x11, 0x22, 0x33, 0x44))

                primary = c.convert_cps1_fm_instrument(bytes(instrument), 12)
                split = c.convert_cps1_fm_instrument(bytes(instrument), 12, split_layer=True)
                self.assertEqual((primary[20], primary[21], primary[26] & 7),
                                 (2, 12, primary_algorithm))
                self.assertEqual(
                    [primary[27 + i * 7 + 5] >> 4 for i in range(4)],
                    primary_order,
                )
                split_algorithm = 1 if algorithm == 6 else 0
                self.assertEqual(
                    (split[20], split[21], split[26] & 7),
                    (3, 12, split_algorithm),
                )
                secondary_order = {
                    2: [1, 4, 0, 0],
                    3: [2, 4, 0, 0],
                    5: [1, 4, 0, 0],
                    6: [3, 4, 0, 0],
                }[algorithm]
                self.assertEqual([split[27 + i * 7 + 5] >> 4 for i in range(4)],
                                 secondary_order)
                secondary_feedback = 3 if algorithm in (2, 5) else 0
                self.assertEqual([split[27 + i * 7 + 6] & 7 for i in range(4)],
                                 [secondary_feedback, 0, 0, 0])
                if algorithm == 2:
                    self.assertEqual(primary[27 + 3], 63 << 2)
                if algorithm == 3:
                    self.assertEqual(primary[27 + 3], (63 - 2 * 3) << 2)
                    self.assertEqual([primary[27 + i * 7 + 6] & 7 for i in range(4)],
                                     [3, 3, 0, 0])

    def test_vm5_total_level_is_passthrough_for_all_algorithms(self):
        source_tl = (12, 24, 36, 64)
        for algorithm in range(8):
            instrument = bytearray(40)
            instrument[5] = algorithm
            with self.subTest(algorithm=algorithm, split_layer=False):
                with patch.object(
                    c,
                    "cps1_operator_attenuation",
                    side_effect=lambda _instrument, op, _direct: source_tl[op],
                ):
                    record = c.convert_cps1_fm_instrument(bytes(instrument), 0)
                order = c.VM5_ALGORITHMS[algorithm][1]
                expected = [63 if op is None else min(63, source_tl[op]) for op in order]
                self.assertEqual(
                    [record[27 + i * 7 + 3] >> 2 for i in range(4)],
                    expected,
                )

        for algorithm in (2, 3, 5, 6):
            instrument = bytearray(40)
            instrument[5] = algorithm
            with self.subTest(algorithm=algorithm, split_layer=True):
                with patch.object(
                    c,
                    "cps1_operator_attenuation",
                    side_effect=lambda _instrument, op, _direct: source_tl[op],
                ):
                    record = c.convert_cps1_fm_instrument(
                        bytes(instrument), 0, split_layer=True
                    )
                order = {
                    2: (0, 3, None, None),
                    3: (1, 3, None, None),
                    5: (0, 3, None, None),
                    6: (2, 3, None, None),
                }[algorithm]
                expected = [63 if op is None else min(63, source_tl[op]) for op in order]
                self.assertEqual(
                    [record[27 + i * 7 + 3] >> 2 for i in range(4)],
                    expected,
                )

    def test_key_scaling_is_only_enabled_for_verified_driver(self):
        self.assertIsNone(c.cps1_key_scaling(bytes(0xC00), "CPS1_V4.25"))
        self.assertIsNone(c.cps1_key_scaling(bytes(0xC00), "CPS1_V3.50"))

    def test_key_scaling_uses_reference_note_and_handles_descending_curves(self):
        codes = bytearray(98)
        codes[49], codes[61] = 0x20, 0x30
        curve = bytearray(128)
        curve[0x10], curve[0x18] = 0x20, 0x40
        curve[0x50], curve[0x58] = 0x40, 0x20
        multiply = bytes((value >> 4) * (value & 15) for value in range(256))
        scaling = c.Cps1KeyScaling(bytes(codes), bytes(curve), multiply)
        self.assertEqual((scaling.attenuation(60, 15), scaling.attenuation(72, 15)), (3, 7))
        self.assertEqual(scaling.vm5_ksl(15), 1)
        self.assertEqual(scaling.vm5_ksl(0x8F), 0)
        instrument = bytearray(40)
        instrument[9] = 15
        record = c.convert_cps1_fm_instrument(bytes(instrument), 0, key_scaling=scaling)
        self.assertEqual((record[30] >> 2, record[30] & 3), (19, 1))
        opm = c.convert_cps1_instrument_to_opm(bytes(instrument), 0, "test", scaling)
        self.assertEqual(int(opm.splitlines()[3].split()[6]), 19)

    def test_key_scaling_halves_attenuation_before_quantization(self):
        scaling = c.Cps1KeyScaling(bytes(98), bytes(128), bytes(256))
        for delta, expected in ((-4, 0), (0, 0), (2, 0), (4, 1), (8, 2), (16, 3)):
            with self.subTest(delta=delta):
                with patch.object(c.Cps1KeyScaling, "attenuation", side_effect=(10 + delta, 10)):
                    self.assertEqual(scaling.vm5_ksl(15), expected)

    @unittest.skipUnless((c.ROM_DIR / "sf2ce.zip").is_file(), "SF2CE ROM not available")
    def test_sf2ce_key_scaling_and_voice_exports(self):
        game = c.read_game(c.BASE_DIR / "games" / "sf2ce.xml")
        with zipfile.ZipFile(c.ROM_DIR / "sf2ce.zip") as archive:
            rom = archive.read(game.roms[0][1])
        scaling = c.cps1_key_scaling(rom, game.version)
        self.assertIsNotNone(scaling)
        instrument = c.load_cps1_instruments(rom, game.tables_offset, game.version)[29]
        self.assertEqual(
            [c.cps1_operator_attenuation(instrument, op)
             + scaling.attenuation_for_key_code(0x4C, instrument[9 + op * 3])
             for op in range(4)],
            [38, 38, 38, 3],
        )
        self.assertEqual(scaling.attenuation(60, 15), 15)
        self.assertEqual(scaling.attenuation(72, 15), 19)
        self.assertEqual(scaling.vm5_ksl(15), 1)
        self.assertEqual(scaling.vm5_ksl(0x8F), 0)

        with tempfile.TemporaryDirectory() as temp_dir:
            vm5 = Path(temp_dir) / "voices.vm5"
            opm = Path(temp_dir) / "voices.opm"
            c.write_vm5_library(rom, game.tables_offset, vm5, game.version, {29}, {29})
            c.write_opm_library(rom, game.tables_offset, "sf2ce", opm, game.version, {29})
            records = vm5.read_bytes()[8:]
            primary = records[:55]
            split = records[55:]
            self.assertEqual(
                [(primary[27 + op * 7 + 3] >> 2, primary[27 + op * 7 + 3] & 3)
                 for op in range(4)],
                [(49, 0), (35, 1), (35, 1), (3, 0)],
            )
            self.assertEqual(
                [(split[27 + op * 7 + 3] >> 2, split[27 + op * 7 + 3] & 3)
                 for op in range(4)],
                [(35, 1), (3, 0), (63, 0), (63, 0)],
            )
            self.assertEqual(
                [int(line.split()[6]) for line in opm.read_text(encoding="utf-8").splitlines()
                 if line.startswith(("M1:", "M2:", "C1:", "C2:"))],
                [35, 35, 35, 3],
            )

    def test_merge_fm_tracks_preserves_notes_and_enables_split_voices(self):
        first = c.Track("FM 1", 0, note_count=1)
        first.events = [
            (0, 0, b"\xc0\x05"), (0, 1, b"\xb0\x0a\x40"),
            (0, 2, b"\x90\x3c\x50"), (12, 0, b"\x80\x3c\x00"),
        ]
        second = c.Track("FM 2", 1, note_count=1)
        second.events = [
            (0, 0, b"\xc1\x05"), (0, 1, b"\xb1\x0a\x40"),
            (0, 2, b"\x91\x40\x70"), (12, 0, b"\x81\x40\x00"),
        ]
        merged = c.merge_fm_tracks([first, second])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].note_count, 2)
        self.assertEqual(
            sorted(merged[0].events, key=lambda event: (event[0], event[1])),
            [
                (0, 0, b"\xc0\x05"), (0, 1, b"\xb0\x0a\x40"),
                (0, 2, b"\x90\x3c\x50"), (0, 2, b"\x90\x40\x70"),
                (12, 0, b"\x80\x3c\x00"), (12, 0, b"\x80\x40\x00"),
            ],
        )
        self.assertEqual(first.note_count, 1)
        split = c.duplicate_split_tracks(merged, {5})
        self.assertEqual([(t.channel, t.bank_lsb, t.note_count) for t in split],
                         [(0, 2, 2), (1, 3, 2)])
        self.assertEqual(
            [payload for _, _, payload in split[1].events if payload[0] == 0x91],
            [b"\x91\x3c\x50", b"\x91\x40\x70"],
        )

    def test_merge_fm_tracks_rejects_incompatible_channels(self):
        def make_track(channel, program=5, controller=64, pitch=60, bend=64):
            return c.Track("FM", channel, events=[
                (0, 0, bytes((0xC0 | channel, program))),
                (0, 1, bytes((0xB0 | channel, 10, controller))),
                (0, 1, bytes((0xE0 | channel, 0, bend))),
                (0, 2, bytes((0x90 | channel, pitch, 100))),
                (12, 0, bytes((0x80 | channel, pitch, 0))),
            ], note_count=1)

        first = make_track(0)
        for second in (
            make_track(1, program=6, pitch=64),
            make_track(1, controller=63, pitch=64),
            make_track(1, bend=63, pitch=64),
            make_track(1, pitch=60),
            make_track(9, pitch=64),
            replace(make_track(1, pitch=64), bank_lsb=c.FM_SPLIT_BANK_LSB),
        ):
            with self.subTest(second=second):
                self.assertEqual(len(c.merge_fm_tracks([first, second])), 2)
        unknown = make_track(1, pitch=64)
        unknown.add(0, 1, b"\xb1\x60\x01")
        self.assertEqual(len(c.merge_fm_tracks([first, unknown])), 2)
        volume_change = make_track(1, pitch=64)
        volume_change.add(6, 1, b"\xb1\x07\x40")
        self.assertEqual(len(c.merge_fm_tracks([first, volume_change])), 2)
        later_same_pitch = make_track(1)
        later_same_pitch.events[-2:] = [
            (24, 2, b"\x91\x3c\x64"), (36, 0, b"\x81\x3c\x00"),
        ]
        self.assertEqual(len(c.merge_fm_tracks([first, later_same_pitch])), 2)
        first_with_ambiguous_order = make_track(0)
        first_with_ambiguous_order.add(0, 2, b"\xb0\x07\x7f")
        second_with_ambiguous_order = make_track(1, pitch=64)
        second_with_ambiguous_order.add(0, 2, b"\xb1\x07\x7f")
        self.assertEqual(len(c.merge_fm_tracks(
            [first_with_ambiguous_order, second_with_ambiguous_order]
        )), 2)

    def test_split_track_duplicates_only_notes_using_split_programs(self):
        track = c.Track("FM 1", 0)
        track.add(0, 0, b"\xc0\x05")
        track.add(8, 2, b"\x90\x3c\x7f")
        track.add(12, 1, b"\xe0\x00\x40")
        track.add(16, 2, b"\x80\x3c\x00")
        track.add(20, 0, b"\xc0\x07")
        track.add(24, 2, b"\x90\x3e\x7f")
        expanded = c.duplicate_split_tracks([track], {5})
        self.assertEqual(len(expanded), 2)
        split = expanded[1]
        self.assertEqual((split.channel, split.bank_lsb, split.note_count), (1, 3, 1))
        self.assertEqual(split.events, [
            (0, 0, b"\xc1\x05"),
            (8, 2, b"\x91\x3c\x7f"),
            (12, 1, b"\xe1\x00\x40"),
            (16, 2, b"\x81\x3c\x00"),
        ])
        self.assertEqual(c.used_fm_programs(expanded), {5, 7})
        midi = c.make_midi(expanded, [])
        self.assertIn(b"\xb1\x20\x03", midi)

    def test_vm5_library_writes_split_voices_in_alternate_bank(self):
        instruments = [bytes(40) for _ in range(7)]
        for program, algorithm in ((2, 2), (3, 3), (5, 5), (6, 6)):
            split_instrument = bytearray(40)
            split_instrument[5] = algorithm
            instruments[program] = bytes(split_instrument)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "split.vm5"
            with patch.object(c, "load_cps1_instruments", return_value=instruments):
                self.assertEqual(
                    c.write_vm5_library(
                        b"", 0, path, "CPS1_V4.25", {2, 3, 5, 6}, {2, 3, 5, 6}
                    ),
                    8,
                )
            data = path.read_bytes()
            self.assertEqual(len(data), 8 + 8 * 55)
            voices = [data[8 + i * 55:8 + (i + 1) * 55] for i in range(8)]
            self.assertEqual([(voice[20], voice[21], voice[26] & 7) for voice in voices],
                             [(2, 2, 4), (2, 3, 4), (2, 5, 5),
                              (2, 6, 0), (3, 2, 0), (3, 3, 0),
                              (3, 5, 0), (3, 6, 1)])

    def test_vm5_feedback_matches_ymfm_phase_depth(self):
        self.assertEqual([c.vm5_feedback(value) for value in range(8)],
                         [0, 1, 2, 3, 6, 7, 7, 7])

    def test_vm5_envelope_conversion(self):
        def convert(rate, key_scale=0, sustain_release=0x00):
            instrument = bytearray(40)
            instrument[5] = 7
            instrument[24] = key_scale << 6 | rate
            instrument[28] = instrument[32] = rate
            instrument[36] = sustain_release
            op = c.convert_cps1_fm_instrument(bytes(instrument), 0)[27:34]
            return {"ar": op[2] >> 4, "dr": op[1] & 15, "sr": op[0] >> 4,
                    "rr": op[1] >> 4, "sl": op[2] & 15, "ksr": op[0] & 1,
                    "ksl": op[3] & 3}

        stopped = convert(0)
        instrument = bytearray(40)
        instrument[20] = 0x57
        self.assertEqual(c.convert_cps1_fm_instrument(bytes(instrument), 0)[32], 0x75)
        self.assertEqual((stopped["ar"], stopped["dr"], stopped["sr"]), (0, 0, 0))
        # Release has no stopped rate on the YM2151.
        self.assertEqual(stopped["rr"], 1)
        results = [convert(rate) for rate in range(1, 32)]
        for name in ("ar", "dr", "sr"):
            values = [result[name] for result in results]
            self.assertEqual(values, sorted(values))
            self.assertEqual((values[0], values[-1]), (1, 15))
        self.assertEqual([convert(1, sustain_release=d1l << 4)["sl"] for d1l in (0, 1, 2, 15)],
                         [0, 1, 2, 15])
        self.assertEqual([(convert(10, ks)["ksr"], convert(10, ks)["ksl"]) for ks in range(4)],
                         [(0, 0), (0, 0), (1, 0), (1, 0)])

    def test_vm5_decay_sustain_release_and_sustain_level_scale_by_resolution(self):
        instrument = bytearray(40)
        instrument[5] = 7
        instrument[24] = 8
        instrument[28] = 15
        instrument[32] = 7
        instrument[36] = 0x23
        op = c.convert_cps1_fm_instrument(bytes(instrument), 0)[27:34]
        self.assertEqual(op[2] >> 4, 4)
        self.assertEqual(op[1] & 15, 7)
        self.assertEqual(op[0] >> 4, 3)
        self.assertEqual(op[1] >> 4, 3)
        self.assertEqual(op[2] & 15, 2)

        instrument[24] = 7
        op = c.convert_cps1_fm_instrument(bytes(instrument), 0)[27:34]
        self.assertEqual(op[2] >> 4, 3)

    def test_vm5_algorithm_3_feedback_controls_synthetic_operator_level(self):
        instrument = bytearray(40)
        instrument[5] = 3
        instrument[20] = 0x27
        for feedback in (0, 1, 5, 7):
            with self.subTest(feedback=feedback):
                instrument[5] = 3 | (feedback << 3)
                record = c.convert_cps1_fm_instrument(bytes(instrument), 0)
                op1 = record[27:34]
                op2 = record[34:41]
                self.assertEqual(op1[:3], b"\x00\x00\x00")
                self.assertEqual(op1[3], (63 - 2 * feedback) << 2)
                self.assertEqual(op1[4], 0)
                self.assertEqual(op1[5], op2[5] & 0xF0)
                self.assertEqual(op1[6], feedback)

    def test_vm5_total_level_is_unchanged_for_modulators_and_carriers(self):
        for tl, expected in ((20, 20), (40, 40), (100, 63)):
            with self.subTest(tl=tl):
                with patch.object(c, "cps1_operator_attenuation", return_value=tl):
                    record = c.convert_cps1_fm_instrument(bytes(40), 0)
                self.assertEqual([record[27 + i * 7 + 3] >> 2 for i in range(4)],
                                 [expected] * 4)

    def test_sparse_voice_exports_keep_program_numbers(self):
        instruments = [bytes([index]) * 40 for index in range(24)]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            vm5, opm = (root / f"voices.{ext}" for ext in ("vm5", "opm"))
            with patch.object(c, "load_cps1_instruments", return_value=instruments):
                self.assertEqual(c.write_vm5_library(b"", 0, vm5, "CPS1_V4.25", {2, 23}), 2)
                self.assertEqual(c.write_opm_library(b"", 0, "test", opm, "CPS1_V4.25", {2, 23}), 2)
            data = vm5.read_bytes()
            self.assertEqual(struct.unpack_from(">I", data, 4)[0], len(data) - 8)
            self.assertEqual(len(data), 8 + 2 * 55)
            self.assertEqual([data[8 + i * 55 + 21] for i in range(2)], [2, 23])
            self.assertEqual(
                [int(line.split()[0][2:]) for line in opm.read_text(encoding="utf-8").splitlines()
                 if line.startswith("@:")],
                [2, 23],
            )

    def test_initial_sysex_keeps_note_timing(self):
        track = c.Track("test", 0)
        track.add(0, 2, b"\x90\x3c\x7f")
        track.add(48, 0, b"\x80\x3c\x00")
        midi = c.make_midi([track], [(0, 500000)])
        pos = 22
        tick = 0
        note_ticks = []
        sysex_events = []

        def read_varlen():
            nonlocal pos
            value = 0
            while True:
                byte = midi[pos]
                pos += 1
                value = (value << 7) | (byte & 0x7f)
                if byte < 0x80:
                    return value

        while pos < len(midi):
            tick += read_varlen()
            status = midi[pos]
            pos += 1
            if status == 0xf0:
                length = read_varlen()
                self.assertEqual(midi[pos + length - 1], 0xf7)
                sysex_events.append((tick, midi[pos:pos + length]))
                pos += length
            elif status == 0xff:
                meta_type = midi[pos]
                pos += 1
                length = read_varlen()
                pos += length
                if meta_type == 0x2f:
                    break
            else:
                self.assertGreaterEqual(status, 0x80)
                kind = status & 0xf0
                if kind in (0x80, 0x90):
                    note_ticks.append((kind, tick))
                pos += 1 if kind in (0xc0, 0xd0) else 2

        self.assertEqual(sysex_events, [
            (0, b"\x7e\x7f\x09\x01\xf7"),
            (0, b"\x7f\x7f\x04\x01\x00\x64\xf7"),
        ])
        self.assertEqual(note_ticks, [(0x90, 0), (0x80, 48)])

    def test_bank_selection_precedes_each_program_change(self):
        fm = c.Track("FM", 0)
        fm.add(0, 1, b"\xc0\x03")
        fm.add(0, 2, b"\x90\x3c\x7f")
        fm.add(48, 1, b"\xc0\x05")
        fm.add(48, 2, b"\x90\x3e\x7f")
        default_fm = c.Track("FM default", 1)
        default_fm.add(0, 2, b"\x91\x40\x7f")
        split_fm = c.Track("FM split", 2, bank_lsb=c.FM_SPLIT_BANK_LSB)
        split_fm.add(0, 2, b"\x92\x40\x7f")
        pcm = c.Track("PCM", 9)
        pcm.add(0, 2, b"\x99\x18\x7f")
        midi = c.make_midi([fm, default_fm, split_fm, pcm], [])
        pos = 22
        tick = 0
        events = []

        def read_varlen():
            nonlocal pos
            value = 0
            while True:
                byte = midi[pos]
                pos += 1
                value = (value << 7) | (byte & 0x7f)
                if byte < 0x80:
                    return value

        while pos < len(midi):
            tick += read_varlen()
            status = midi[pos]
            pos += 1
            if status in (0xf0, 0xf7):
                length = read_varlen()
                pos += length
            elif status == 0xff:
                meta_type = midi[pos]
                pos += 1
                length = read_varlen()
                pos += length
                if meta_type == 0x2f:
                    break
            else:
                size = 1 if status & 0xf0 in (0xc0, 0xd0) else 2
                events.append((tick, bytes((status,)) + midi[pos:pos + size]))
                pos += size

        for i, (at, payload) in enumerate(events):
            if payload[0] & 0xf0 != 0xc0:
                continue
            channel = payload[0] & 0x0f
            msb, lsb = (125, 0) if channel == 9 else (124, 3 if channel == 2 else 2)
            self.assertEqual(events[i - 2:i], [
                (at, bytes((0xb0 | channel, 0, msb))),
                (at, bytes((0xb0 | channel, 32, lsb))),
            ])
        self.assertIn((0, b"\xb1\x00\x7c"), events)
        self.assertIn((0, b"\xb1\x20\x02"), events)
        self.assertIn((0, b"\xb0\x07\x7f"), events)
        self.assertIn((0, b"\xb0\x0b\x7f"), events)
        for channel in (0, 1, 2, 9):
            self.assertIn((0, bytes((0xb0 | channel, 127, 0))), events)
            self.assertFalse(any(payload[:2] == bytes((0xb0 | channel, 126))
                                 for _, payload in events))
        self.assertEqual([(at, payload) for at, payload in events if payload[0] == 0xc9],
                         [(0, b"\xc9\x02")])
        self.assertEqual([(at, payload) for at, payload in events
                          if payload[:2] == b"\xb9\x07"], [(0, b"\xb9\x07\x7f")])
        self.assertIn((48, b"\xc0\x05"), events)

    def test_pcm_volume_is_per_note_and_independent_per_track(self):
        data = bytearray(0x90)
        data[0x21:0x23] = (0x40).to_bytes(2, "big")
        data[0x23:0x25] = (0x60).to_bytes(2, "big")
        data[0x40:0x4c] = bytes((0x08, 1, 0x07, 8, 0x21, 0x07, 6, 0x21, 0x07, 9, 0x21, 0x17))
        data[0x60:0x65] = bytes((0x08, 2, 0x07, 4, 0x21))
        data[0x65] = 0x17
        tracks, _ = c.decode_sequence(bytes(data), 0x10, "PCM", {1: 24, 2: 25})
        self.assertEqual(len(tracks), 1)
        pcm = tracks[0]
        self.assertEqual(
            sorted((tick, payload[1], payload[2]) for tick, _, payload in pcm.events
                   if payload[0] == 0x99),
            [(0, 24, 127), (0, 25, 32), (3, 24, 64)],
        )
        self.assertFalse(any(payload[:2] == b"\xb9\x07" for _, _, payload in pcm.events))
        self.assertEqual(pcm.note_count, 3)

    def test_global_transpose_applies_to_all_tracks_from_its_tick(self):
        data = bytearray(0x90)
        data[0x13:0x15] = (0x40).to_bytes(2, "big")
        data[0x15:0x17] = (0x60).to_bytes(2, "big")
        # Track 1 plays a note before track 2 changes the transpose, and one after.
        data[0x40:0x43] = bytes((0x21, 0x21, 0x17))
        data[0x60:0x65] = bytes((0x21, 0x0A, 0xFF, 0x21, 0x17))
        tracks, _ = c.decode_sequence(bytes(data), 0x10, "transpose", {})
        for track in tracks:
            self.assertEqual(
                [payload[1] for _, _, payload in track.events if payload[0] & 0xF0 == 0x90],
                [12, 11],
            )

    def test_instrument_transpose_follows_program_change(self):
        data = bytes((0x21, 0x08, 1, 0x21, 0x08, 0, 0x21, 0x17))
        track, _ = c.decode_track(data, 0, 0, "FM", {}, instrument_transposes=[0, 12])
        self.assertEqual(
            [payload[1] for _, _, payload in track.events if payload[0] == 0x90],
            [12, 24, 12],
        )

    def test_fm_volume_moves_to_velocity_for_all_versions(self):
        for version in ("CPS1_V2.00", "CPS1_V3.50", "CPS1_V4.25", "CPS1_V5.00", "CPS1_V5.02"):
            with self.subTest(version=version):
                track, _ = c.decode_track(
                    bytes((0x07, 127, 0x21, 0x07, 123, 0x21,
                           0x07, 107, 0x21, 0x07, 0, 0x21, 0x17)),
                    0, 0, "FM", {}, version=version,
                )
                self.assertEqual(
                    [(tick, payload[2]) for tick, _, payload in track.events
                     if payload[0] == 0x90],
                    [(0, 127), (3, 107), (6, 54), (9, 127)],
                )
                self.assertEqual(
                    [(tick, payload[2]) for tick, _, payload in track.events
                     if payload[:2] == b"\xb0\x07"],
                    [(9, 0)],
                )
                self.assertEqual(track.note_count, 4)

    def test_v1_fm_volume_moves_to_velocity(self):
        track, _ = c.decode_track_v1(
            bytes((0x0d, 0xfc, 0x41, 0x0d, 0xec, 0x41, 0x0d, 0x80, 0x41, 0x0f)),
            0, 0, "FM",
        )
        self.assertEqual(
            [(tick, payload[2]) for tick, _, payload in track.events if payload[0] == 0x90],
            [(0, 107), (3, 54), (6, 127)],
        )
        self.assertIn((6, 1, b"\xb0\x07\x00"), track.events)
        self.assertEqual(track.note_count, 3)

    def test_tied_volume_change_does_not_retrigger_or_double_attenuate(self):
        data = bytes((0x07, 0, 0x01, 0x21, 0x07, 123, 0x22,
                      0x01, 0x22, 0x23, 0x17))
        track, _ = c.decode_track(data, 0, 0, "FM", {})
        self.assertEqual(
            [(tick, payload[2]) for tick, _, payload in track.events if payload[0] == 0x90],
            [(0, 127), (9, 107)],
        )
        self.assertEqual(
            [(tick, payload[2]) for tick, _, payload in track.events if payload[:2] == b"\xb0\x07"],
            [(0, 0), (3, 107), (9, 127)],
        )
        self.assertTrue(any(tick == 3 and payload[0] == 0xe0 for tick, _, payload in track.events))
        split = c.duplicate_split_tracks([track], {0})[1]
        self.assertEqual(
            [(tick, payload[1:]) for tick, _, payload in split.events if payload[0] in (0x91, 0xb1, 0xe1)],
            [(tick, payload[1:]) for tick, _, payload in track.events if payload[0] in (0x90, 0xb0, 0xe0)],
        )

    def test_tie_ending_at_current_pitch_keeps_note_and_detune(self):
        data = bytes((0x0c, 0x0c, 0x01, 0x21, 0x22, 0x01, 0x22, 0x23, 0x17))
        track, _ = c.decode_track(data, 0, 0, "FM", {})
        self.assertEqual(
            [(tick, payload[1]) for tick, _, payload in track.events if payload[0] == 0x90],
            [(0, 12), (9, 14)],
        )
        self.assertEqual(
            [(tick, payload[1]) for tick, _, payload in track.events if payload[0] == 0x80],
            [(8, 12), (11, 14)],
        )
        bends = [(tick, payload[1] | payload[2] << 7)
                 for tick, _, payload in track.events if payload[0] == 0xe0]
        self.assertNotIn((6, 8192), bends)
        self.assertIn((3, round(8192 + 1.0025 * 8192 / 18)), bends)
        self.assertIn((8, round(8192 + 0.0025 * 8192 / 18)), bends)

    def test_tie_bend_range_expands_for_large_intervals(self):
        data = bytearray(0x60)
        data[0x11:0x13] = (0x40).to_bytes(2, "big")
        notes = bytes((0x01, 0x21, 0x09, 1, 0x21, 0x09, 2, 0x21, 0x01, 0x21, 0x17))
        data[0x40:0x40 + len(notes)] = notes
        tracks, _ = c.decode_sequence(bytes(data), 0x10, "large tie", {})
        events = tracks[0].events
        self.assertIn((0, 0, b"\xb0\x06\x18"), events)
        bends = [(tick, payload[1] | payload[2] << 7)
                 for tick, _, payload in events if payload[0] == 0xe0]
        self.assertIn((3, 12288), bends)
        self.assertIn((6, 16383), bends)
        self.assertEqual(
            [(tick, payload[1]) for tick, _, payload in events if payload[0] == 0x90],
            [(0, 12)],
        )
        split = c.duplicate_split_tracks(tracks, {0})[1]
        self.assertIn((0, 0, bytes((0xb1, 6, 24))), split.events)

    def test_detune_change_during_tie_preserves_full_pitch_interval(self):
        track, _ = c.decode_track(
            bytes((0x01, 0x21, 0x22, 0x0c, 0xf1, 0x22, 0x01, 0x22, 0x17)),
            0, 0, "FM", {},
        )
        bends = [(tick, payload[1] | payload[2] << 7)
                 for tick, _, payload in track.events if payload[0] == 0xe0]
        self.assertIn((3, round(8192 + 8192 / 18)), bends)
        self.assertIn((6, round(8192 + 0.9975 * 8192 / 18)), bends)
        self.assertIn((11, round(8192 - 0.0025 * 8192 / 18)), bends)

    def test_v1_tie_bend_range_expands_for_large_intervals(self):
        data = bytearray(0x60)
        data[0x11:0x13] = (0x40).to_bytes(2, "little")
        notes = bytes((0x01, 0xff, 0x21, 0x41, 0x07, 24, 0x41, 0x0f))
        data[0x40:0x40 + len(notes)] = notes
        tracks, _ = c.decode_sequence(bytes(data), 0x10, "large tie", {}, "CPS1_V1.00")
        self.assertIn((0, 0, b"\xb0\x06\x18"), tracks[0].events)
        self.assertTrue(any(tick == 3 and payload == b"\xe0\x7f\x7f"
                            for tick, _, payload in tracks[0].events))

    def test_tie_ending_on_a_different_pitch_retriggers(self):
        track, _ = c.decode_track(
            bytes((0x01, 0x21, 0x22, 0x01, 0x21, 0x17)), 0, 0, "FM", {}
        )
        self.assertEqual(
            [(tick, payload[1]) for tick, _, payload in track.events if payload[0] == 0x90],
            [(0, 12), (6, 12)],
        )

    def test_v1_tie_pitch_and_volume_change_without_retrigger(self):
        data = bytes((0x01, 0xff, 0x21, 0x41, 0x0d, 0xfc, 0x42, 0x43, 0x0f))
        track, _ = c.decode_track_v1(data, 0, 0, "FM")
        self.assertEqual(
            [(tick, payload[1], payload[2]) for tick, _, payload in track.events if payload[0] == 0x90],
            [(0, 13, 127), (6, 15, 107)],
        )
        self.assertEqual(
            [(tick, payload[1]) for tick, _, payload in track.events if payload[0] == 0x80],
            [(5, 13), (8, 15)],
        )
        self.assertEqual(
            [(tick, payload[2]) for tick, _, payload in track.events if payload[:2] == b"\xb0\x07"],
            [(3, 107), (6, 127)],
        )
        bends = [(tick, payload[1] | payload[2] << 7)
                 for tick, _, payload in track.events if payload[0] == 0xe0]
        self.assertIn((3, round(8192 + 8192 / 18)), bends)
        self.assertIn((5, 8192), bends)

    def test_v1_pitch_command_combines_with_tied_pitch(self):
        data = bytes((0x01, 0xff, 0x22, 0x41, 0x42, 0x08, 0x0c, 0x42, 0x0f))
        track, _ = c.decode_track_v1(data, 0, 0, "FM")
        bends = [(tick, payload[1] | payload[2] << 7)
                 for tick, _, payload in track.events if payload[0] == 0xe0]
        self.assertIn((6, round(8192 + 1.04 * 8192 / 18)), bends)
        self.assertIn((8, round(8192 + 0.04 * 8192 / 18)), bends)

    def test_v5_music_master_volume_is_shared_but_effects_ignore_it(self):
        data = bytearray(0x80)
        data[0x11:0x13] = (0x30).to_bytes(2, "big")
        data[0x13:0x15] = (0x50).to_bytes(2, "big")
        data[0x40:0x46] = bytes((0x07, 123, 0x21, 0x21, 0x21, 0x17))
        data[0x60:0x65] = bytes((0x21, 0x1a, 63, 0x21, 0x17))
        tracks, _ = c.decode_sequence(bytes(data), 0x10, "music", {}, "CPS1_V5.00")
        self.assertEqual(
            [(tick, payload[2]) for tick, _, payload in tracks[0].events if payload[0] == 0x90],
            [(0, 107), (3, 107), (6, 7)],
        )
        data[0x10] = 1
        tracks, _ = c.decode_sequence(bytes(data), 0x10, "effect", {}, "CPS1_V5.00")
        self.assertEqual(
            [payload[2] for _, _, payload in tracks[0].events if payload[0] == 0x90],
            [107, 107, 107],
        )

    def test_v5_music_uses_game_master_volume_at_start(self):
        data = bytearray(0x60)
        data[0x11:0x13] = (0x30).to_bytes(2, "big")
        data[0x40:0x44] = bytes((0x07, 127, 0x21, 0x17))
        tracks, _ = c.decode_sequence(
            bytes(data), 0x10, "music", {}, "CPS1_V5.02", game_master_volume=63
        )
        self.assertEqual(
            [payload[2] for _, _, payload in tracks[0].events if payload[0] == 0x90],
            [8],
        )

    def test_v4_music_combines_header_and_sequence_master_attenuation(self):
        data = bytearray(0x80)
        data[0x11:0x13] = (0x40).to_bytes(2, "big")
        data[0x13:0x15] = (0x60).to_bytes(2, "big")
        data[0x40:0x46] = bytes((0x07, 123, 0x21, 0x21, 0x21, 0x17))
        data[0x60:0x65] = bytes((0x21, 0x1a, 125, 0x21, 0x17))
        tracks, _ = c.decode_sequence(
            bytes(data), 0x10, "music", {}, "CPS1_V4.25", game_master_volume=124
        )
        self.assertEqual(
            [(tick, payload[2]) for tick, _, payload in tracks[0].events if payload[0] == 0x90],
            [(0, 94), (3, 94), (6, 86)],
        )
        data[0x10] = 1
        tracks, _ = c.decode_sequence(
            bytes(data), 0x10, "effect", {}, "CPS1_V4.25", game_master_volume=124
        )
        self.assertEqual(
            [payload[2] for _, _, payload in tracks[0].events if payload[0] == 0x90],
            [107, 107, 98],
        )

    def test_channel_detune_is_one_sixteenth_for_v2_to_v5(self):
        for version in ("CPS1_V2.00", "CPS1_V3.50", "CPS1_V4.25",
                        "CPS1_V5.00", "CPS1_V5.02"):
            for value, expected_cents in ((0x00, 0), (0x0C, 0.25), (0xF1, -0.25),
                                          (0x7C, 3.0625), (0x80, -3.0625)):
                with self.subTest(version=version, value=value):
                    track, _ = c.decode_track(
                        bytes((0x0C, value, 0x17)), 0, 0, "FM", {}, version=version
                    )
                    bend = next(payload for _, _, payload in track.events if payload[0] == 0xE0)
                    wheel = bend[1] | (bend[2] << 7)
                    expected_wheel = round(
                        8192 + expected_cents / 100 * (8192 / 18)
                    )
                    self.assertEqual(wheel, expected_wheel)


if __name__ == "__main__":
    unittest.main()

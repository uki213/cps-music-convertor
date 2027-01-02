# -*- coding: utf-8 -*-
import sys
import unittest
import tempfile
import struct
import array
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import convert_to_midi as c
import make_sf2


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

    def test_vm5_bank_and_names_identify_mismatched_algorithms(self):
        ym_routes = (
            ({(0, 2), (2, 1), (1, 3)}, {3}),
            ({(0, 1), (2, 1), (1, 3)}, {3}),
            ({(2, 1), (0, 3), (1, 3)}, {3}),
            ({(0, 2), (2, 3), (1, 3)}, {3}),
            ({(0, 2), (1, 3)}, {2, 3}),
            ({(0, 2), (0, 1), (0, 3)}, {1, 2, 3}),
            ({(0, 2)}, {1, 2, 3}),
            (set(), {0, 1, 2, 3}),
        )
        vm_routes = {
            2: (set(), {0, 1, 2, 3}),
            3: ({(1, 2), (0, 3), (2, 3)}, {3}),
            4: ({(0, 1), (1, 2), (2, 3)}, {3}),
            5: ({(0, 1), (2, 3)}, {1, 3}),
            6: ({(1, 2), (2, 3)}, {0, 3}),
            7: ({(1, 2)}, {0, 2, 3}),
        }
        for algorithm in range(8):
            for feedback in (0, 5):
                with self.subTest(algorithm=algorithm, feedback=feedback):
                    instrument = bytearray(40)
                    instrument[5] = algorithm | feedback << 3
                    instrument[20:24] = bytes((1, 2, 3, 4))
                    record = c.convert_cps1_fm_instrument(bytes(instrument), 23)
                    order = [record[27 + i * 7 + 5] >> 4 for i in range(4)]
                    self.assertEqual(sorted(order), [1, 2, 3, 4])
                    order = [value - 1 for value in order]
                    edges, outputs = vm_routes[record[26] & 7]
                    routes_match = (
                        ({(order[a], order[b]) for a, b in edges},
                         {order[op] for op in outputs}) == ym_routes[algorithm]
                        and (feedback == 0 or order[0] == 0)
                    )
                    self.assertEqual(routes_match, algorithm in (0, 2, 4, 7)
                                     or (algorithm in (3, 6) and feedback == 0))
                    name = record[2:18].split(b"\x00", 1)[0].decode("ascii")
                    self.assertEqual(name, "@023" if routes_match else "@023 *")
                    self.assertEqual(record[27 + 6] & 7, feedback)
                    self.assertEqual([record[27 + i * 7 + 6] & 7 for i in range(1, 4)],
                                     [0, 0, 0])
                    self.assertEqual(tuple(record[19:22]), (124, 2, 23))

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
                         [0, 4, 7, 15])
        self.assertEqual([(convert(10, ks)["ksr"], convert(10, ks)["ksl"]) for ks in range(4)],
                         [(0, 0), (0, 0), (1, 0), (1, 0)])

    def test_vm5_total_level_keeps_carriers_and_offsets_modulators(self):
        # YM2151 algorithm 0 is a serial chain: only the last operator is a carrier.
        for tl, modulator, carrier in ((20, 0, 20), (40, 14, 40), (100, 63, 63)):
            with self.subTest(tl=tl):
                with patch.object(c, "cps1_operator_attenuation", return_value=tl):
                    record = c.convert_cps1_fm_instrument(bytes(40), 0)
                self.assertEqual([record[27 + i * 7 + 3] >> 2 for i in range(4)],
                                 [modulator] * 3 + [carrier])

    def test_sparse_voice_exports_and_sf2_keep_program_numbers(self):
        instruments = [bytes([index]) * 40 for index in range(24)]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            vm5, opm, sf2 = (root / f"voices.{ext}" for ext in ("vm5", "opm", "sf2"))
            with patch.object(c, "load_cps1_instruments", return_value=instruments):
                self.assertEqual(c.write_vm5_library(b"", 0, vm5, "CPS1_V4.25", {2, 23}), 2)
                self.assertEqual(c.write_opm_library(b"", 0, "test", opm, "CPS1_V4.25", {2, 23}), 2)
            data = vm5.read_bytes()
            self.assertEqual(struct.unpack_from(">I", data, 4)[0], len(data) - 8)
            self.assertEqual(len(data), 8 + 2 * 55)
            self.assertEqual([data[8 + i * 55 + 21] for i in range(2)], [2, 23])
            parsed = make_sf2.parse_opm(opm)
            self.assertEqual([item["number"] for item in parsed], [2, 23])
            samples = [
                {"name": str(number), "number": number, "data": array.array("h", [0] * 4),
                 "rate": 44100, "root_key": 60}
                for number in (2, 23)
            ]
            make_sf2.write_sf2(sf2, samples, ["two", "twentythree"], [], "test")
            data = sf2.read_bytes()
            phdr = data.index(b"phdr") + 8
            self.assertEqual([struct.unpack_from("<H", data, phdr + 38 * i + 20)[0]
                              for i in range(2)], [2, 23])

    def test_initial_sysex_keeps_note_timing(self):
        track = c.Track("test", 0)
        track.add(0, 2, b"\x90\x3c\x7f")
        track.add(48, 0, b"\x80\x3c\x00")
        midi = c.make_midi([track], [(0, 500000)])
        pos = 22
        tick = 0
        note_ticks = []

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

        self.assertEqual(note_ticks, [(0x90, 0), (0x80, 48)])

    def test_bank_selection_precedes_each_program_change(self):
        fm = c.Track("FM", 0)
        fm.add(0, 1, b"\xc0\x03")
        fm.add(0, 2, b"\x90\x3c\x7f")
        fm.add(48, 1, b"\xc0\x05")
        fm.add(48, 2, b"\x90\x3e\x7f")
        default_fm = c.Track("FM default", 1)
        default_fm.add(0, 2, b"\x91\x40\x7f")
        pcm = c.Track("PCM", 9)
        pcm.add(0, 2, b"\x99\x18\x7f")
        midi = c.make_midi([fm, default_fm, pcm], [])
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
            msb, lsb = (125, 0) if channel == 9 else (124, 2)
            self.assertEqual(events[i - 2:i], [
                (at, bytes((0xb0 | channel, 0, msb))),
                (at, bytes((0xb0 | channel, 32, lsb))),
            ])
        self.assertIn((0, b"\xb1\x00\x7c"), events)
        self.assertIn((0, b"\xb1\x20\x02"), events)
        self.assertIn((0, b"\xc9\x00"), events)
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

    def test_fm_volume_still_uses_cc7(self):
        track, _ = c.decode_track(bytes((0x07, 42, 0x21, 0x17)), 0, 0, "FM", {})
        self.assertIn((0, 1, b"\xb0\x07\x2a"), track.events)
        self.assertIn((0, 2, b"\x90\x0c\x7f"), track.events)


if __name__ == "__main__":
    unittest.main()

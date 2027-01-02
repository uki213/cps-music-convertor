# -*- coding: utf-8 -*-
import sys
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()

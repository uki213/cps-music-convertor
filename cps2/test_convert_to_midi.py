import unittest
from pathlib import Path

from cps2 import convert_to_midi


class ProgramModulationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.metadata = convert_to_midi.read_game_metadata(
            Path(__file__).parent / "games" / "xmcota.xml"
        )
        self.sequence = bytes((0x08, 24, 0x1B, 30, 0x04, 5, 0xE1, 0x17))

    def test_false_config_uses_pitchwheel_vibrato(self) -> None:
        self.assertEqual(
            self.metadata.program_modulation_enabled,
            {(0, 24): False, (0, 25): False},
        )
        self.assertEqual(self.metadata.program_modulation_advance_ms, {(0, 24): 32})
        track, _ = convert_to_midi.decode_track(
            self.sequence,
            0,
            0,
            "test",
            program_modulation_enabled=self.metadata.program_modulation_enabled,
        )

        pitch_wheels = [
            message[1] | (message[2] << 7)
            for _, _, message in track.events
            if message[0] == 0xE0
        ]
        modulation_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 1
        ]

        self.assertTrue(any(value != 8192 for value in pitch_wheels))
        self.assertEqual(pitch_wheels[-1], 8192)
        self.assertFalse(any(modulation_values))

    def test_advance_time_reduces_vibrato_pitchwheel_events(self) -> None:
        track, _ = convert_to_midi.decode_track(
            self.sequence,
            0,
            0,
            "test",
            program_modulation_enabled={(0, 24): False},
            program_modulation_advance_ms={(0, 24): 32},
        )

        pitch_wheels = [
            message[1] | (message[2] << 7)
            for _, _, message in track.events
            if message[0] == 0xE0
        ]
        unthrottled_track, _ = convert_to_midi.decode_track(
            self.sequence,
            0,
            0,
            "test",
            program_modulation_enabled={(0, 24): False},
        )
        unthrottled_pitch_wheels = [
            message
            for _, _, message in unthrottled_track.events
            if message[0] == 0xE0
        ]

        self.assertLess(len(pitch_wheels), len(unthrottled_pitch_wheels))
        self.assertEqual(pitch_wheels[-1], 8192)

    def test_unconfigured_program_keeps_cc1_vibrato(self) -> None:
        track, _ = convert_to_midi.decode_track(self.sequence, 0, 0, "test")

        modulation_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 1
        ]
        pitch_wheels = [
            message
            for _, _, message in track.events
            if message[0] == 0xE0
        ]

        self.assertEqual(modulation_values, [32, 0])
        self.assertFalse(pitch_wheels)

    def test_rule_only_applies_to_matching_program(self) -> None:
        sequence = bytes((0x08, 25, 0x1B, 30, 0x04, 5, 0xE1, 0x17))
        track, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "test",
            program_modulation_enabled={(0, 24): False},
        )

        modulation_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 1
        ]
        pitch_wheels = [
            message
            for _, _, message in track.events
            if message[0] == 0xE0
        ]

        self.assertEqual(modulation_values, [32, 0])
        self.assertFalse(pitch_wheels)

    def test_explicit_zero_lfo_rate_disables_pitch_vibrato(self) -> None:
        sequence = bytes((0x08, 24, 0x1A, 0, 0x1B, 30, 0x04, 5, 0xE1, 0x17))
        track, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "test",
            program_modulation_enabled=self.metadata.program_modulation_enabled,
        )

        pitch_wheels = [
            message
            for _, _, message in track.events
            if message[0] == 0xE0
        ]

        self.assertFalse(pitch_wheels)


class MidiTrackCompressionTests(unittest.TestCase):
    def test_equal_pitch_bends_on_different_channels_are_preserved(self) -> None:
        track = convert_to_midi.make_midi_track(
            [
                (0, 1, bytes((0xE0, 0, 64))),
                (0, 1, bytes((0xE1, 0, 64))),
            ],
            "test",
        )

        payload = track[8:]
        self.assertIn(bytes((0, 0xE0, 0, 64)), payload)
        self.assertIn(bytes((0, 0xE1, 0, 64)), payload)


if __name__ == "__main__":
    unittest.main()

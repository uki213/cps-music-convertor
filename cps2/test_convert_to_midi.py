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
        self.assertEqual(self.metadata.global_modulation_advance_ms, 64)
        self.assertEqual(self.metadata.global_pitch_bend_advance_ms, 64)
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

    def test_global_advance_time_applies_to_unconfigured_programs(self) -> None:
        track, _ = convert_to_midi.decode_track(
            self.sequence,
            0,
            0,
            "test",
            program_modulation_enabled={(0, 24): False},
            global_modulation_advance_ms=32,
        )
        unthrottled_track, _ = convert_to_midi.decode_track(
            self.sequence,
            0,
            0,
            "test",
            program_modulation_enabled={(0, 24): False},
        )

        pitch_wheels = [
            message
            for _, _, message in track.events
            if message[0] == 0xE0
        ]
        unthrottled_pitch_wheels = [
            message
            for _, _, message in unthrottled_track.events
            if message[0] == 0xE0
        ]

        self.assertLess(len(pitch_wheels), len(unthrottled_pitch_wheels))

    def test_global_pitch_bend_advance_time_reduces_portamento_wheel_events(self) -> None:
        sequence = bytes((
            0x08, 24,
            0x04, 5,
            0x01,
            0xE1,
            0x0D, 4,
            0xE2,
            0x04, 5,
            0xE1,
            0x17,
        ))
        track, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "test",
            global_pitch_bend_advance_ms=64,
        )
        unthrottled_track, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "test",
        )

        pitch_wheels = [
            message
            for _, _, message in track.events
            if message[0] == 0xE0
        ]
        unthrottled_pitch_wheels = [
            message
            for _, _, message in unthrottled_track.events
            if message[0] == 0xE0
        ]

        self.assertLess(len(pitch_wheels), len(unthrottled_pitch_wheels))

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


class GlobalTransposeTests(unittest.TestCase):
    def test_transpose_command_can_be_shared_with_other_tracks(self) -> None:
        source_track, _ = convert_to_midi.decode_track(
            bytes((0x0A, 2, 0x17)),
            0,
            0,
            "source",
        )
        target_sequence = bytes((0x04, 5, 0xE1, 0x17))
        target_track, _ = convert_to_midi.decode_track(
            target_sequence,
            0,
            1,
            "target",
            global_transpose_timeline=tuple(source_track.global_transpose_events),
        )

        note_ons = [
            message[1]
            for _, _, message in target_track.events
            if message[0] == 0x91
        ]

        self.assertEqual(source_track.global_transpose_events, [(0, 2)])
        self.assertEqual(note_ons, [62])


class PanVolumeCompensationTests(unittest.TestCase):
    def test_multiplier_is_unity_at_center_and_configured_at_edges(self) -> None:
        self.assertEqual(convert_to_midi.pan_volume_multiplier(64, 0.7), 1.0)
        self.assertEqual(convert_to_midi.pan_volume_multiplier(0, 0.7), 0.7)
        self.assertEqual(convert_to_midi.pan_volume_multiplier(126, 0.7), 0.7)
        self.assertEqual(convert_to_midi.pan_volume_multiplier(127, 0.7), 0.7)

    def test_pan_changes_recalculate_expression_for_both_edges(self) -> None:
        for pan_operand, expected_pan in ((0, 0), (32, 126)):
            with self.subTest(pan=expected_pan):
                track, _ = convert_to_midi.decode_track(
                    bytes((0x18, pan_operand, 0x1C, 63, 0x17)),
                    0,
                    0,
                    "test",
                    pan_edge_volume=0.7,
                )

                pan_values = [
                    message[2]
                    for _, _, message in track.events
                    if message[0] == 0xB0 and message[1] == 10
                ]
                expression_values = [
                    message[2]
                    for _, _, message in track.events
                    if message[0] == 0xB0 and message[1] == 11
                ]

                self.assertEqual(pan_values, [expected_pan])
                self.assertEqual(expression_values, [127, 89, 45])

    def test_default_does_not_attenuate_hard_pan(self) -> None:
        track, _ = convert_to_midi.decode_track(
            bytes((0x18, 32, 0x17)),
            0,
            0,
            "test",
        )

        expression_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 11
        ]

        self.assertEqual(expression_values, [127, 127])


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

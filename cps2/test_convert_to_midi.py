import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cps2 import convert_to_midi


class ScopedMidiRulesTests(unittest.TestCase):
    def test_scoped_rules_override_by_scope_and_setting(self) -> None:
        source = (Path(__file__).parent / "games" / "xmcota.xml").read_text(encoding="utf-8")
        source = source.replace(
            "<midi>",
            '<midi><expression fixed="true"/><program-change-all-sound-off value="true"/>'
            '<drum-map bank="0" prg="24" note="3" to="4"/>'
            '<modulation bank="0" prg="24" value="false" advance-time="12"/>',
            1,
        ).replace(
            '<title code="0x1a">QSound Logo</title>',
            '<title code="0x1a">QSound Logo'
            '<transpose bank="0" prg="25" value="5"/>'
            '<modulation value="true"/>'
            '<pitch-bend advance-time="40"/>'
            '<track><expression fixed="false"/><drum-map bank="0" prg="24" note="5" to="6"/></track>'
            '<track no="1"><expression fixed="true"/><program-change-all-sound-off value="false"/>'
            '<transpose bank="0" prg="25" value="7"/>'
            '<drum-map bank="0" prg="24" note="8" to="9"/>'
            '<modulation bank="0" prg="24" value="false"/>'
            '<pitch-bend bank="0" prg="24" advance-time="20"/></track>'
            '</title>',
            1,
        )
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "game.xml"
            path.write_text(source, encoding="utf-8")
            metadata = convert_to_midi.read_game_metadata(path)

        first = metadata.rules_for_track(0x1A, 0)
        other = metadata.rules_for_track(0x1A, 1)
        unrelated = metadata.rules_for_track(0x1C, 0)
        self.assertEqual(first.transposes[(0, 25)], 7)
        self.assertEqual(other.transposes[(0, 25)], 5)
        self.assertEqual(unrelated.transposes[(0, 25)], -12)
        self.assertEqual(first.dtracks[(0, 24)], convert_to_midi.DTrackMapping(8, 9))
        self.assertEqual(other.dtracks[(0, 24)], convert_to_midi.DTrackMapping(5, 6))
        self.assertEqual(unrelated.dtracks[(0, 24)], convert_to_midi.DTrackMapping(3, 4))
        self.assertTrue(first.fixed_expression)
        self.assertFalse(other.fixed_expression)
        self.assertFalse(first.all_sound_off)
        self.assertTrue(other.all_sound_off)
        self.assertEqual(first.modulation, {None: True, (0, 24): False})
        self.assertEqual(other.modulation, {None: True})
        self.assertEqual(first.modulation_advance[(0, 24)], 12)
        self.assertEqual(first.pitch_bend_advance, {None: 40, (0, 24): 20})

    def test_global_modulation_false_uses_pitch_vibrato(self) -> None:
        track, _ = convert_to_midi.decode_track(
            bytes((0x08, 24, 0x1B, 30, 0x04, 5, 0xE1, 0x17)),
            0, 0, "test", global_modulation_enabled=False,
        )
        self.assertTrue(any(message[0] == 0xE0 for _, _, message in track.events))
        self.assertFalse(any(message[0] == 0xB0 and message[1] == 1 and message[2]
                             for _, _, message in track.events))

    def test_duplicate_rules_in_same_scope_are_rejected(self) -> None:
        source = (Path(__file__).parent / "games" / "xmcota.xml").read_text(encoding="utf-8")
        source = source.replace(
            '<title code="0x1a">QSound Logo</title>',
            '<title code="0x1a">QSound Logo'
            '<track no="1"><modulation value="true"/></track>'
            '<track no="1"><modulation value="false"/></track></title>',
            1,
        )
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "game.xml"
            path.write_text(source, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate MIDI modulation"):
                convert_to_midi.read_game_metadata(path)

    def test_old_element_names_are_rejected_in_all_scopes(self) -> None:
        source = (Path(__file__).parent / "games" / "xmcota.xml").read_text(encoding="utf-8")
        for old, new in (
            ("dtrack", "drum-map"),
            ("all-sound-off", "program-change-all-sound-off"),
        ):
            for scope in ("midi", "title", "track"):
                with self.subTest(old=old, scope=scope), TemporaryDirectory() as temp_dir:
                    old_element = f"<{old} />"
                    if scope == "midi":
                        xml = source.replace("<midi>", f"<midi>{old_element}", 1)
                    else:
                        content = old_element if scope == "title" else f"<track>{old_element}</track>"
                        xml = source.replace(
                            '<title code="0x1a">QSound Logo</title>',
                            f'<title code="0x1a">QSound Logo{content}</title>',
                            1,
                        )
                    path = Path(temp_dir) / "game.xml"
                    path.write_text(xml, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, f"use <{new}>"):
                        convert_to_midi.read_game_metadata(path)


class TitleMonomodeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.xml_path = Path(__file__).parent / "games" / "xmcota.xml"
        self.metadata = convert_to_midi.read_game_metadata(self.xml_path)

    def test_title_monomode_attribute_is_parsed(self) -> None:
        self.assertEqual(self.metadata.monomode_titles, frozenset({0x06}))

    def test_fixed_expression_track_is_parsed_per_title(self) -> None:
        self.assertEqual(
            {
                (code, slot)
                for code in self.metadata.titles
                for slot in range(16)
                if self.metadata.rules_for_track(code, slot).fixed_expression
            },
            {(0x03, 4), (0x03, 8)} | {(0x06, slot) for slot in range(16)},
        )

    def test_all_sound_off_track_is_parsed_per_title(self) -> None:
        self.assertEqual(
            self.metadata.all_sound_off_tracks,
            {0x07: frozenset({5, 11})},
        )

    def test_invalid_title_monomode_value_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            invalid_xml = Path(temp_dir) / "xmcota.xml"
            invalid_xml.write_text(
                self.xml_path.read_text(encoding="utf-8").replace(
                    'monomode="true"', 'monomode="ture"'
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "monomode"):
                convert_to_midi.read_game_metadata(invalid_xml)

    def test_monomode_ties_switch_notes_without_pitch_bends(self) -> None:
        sequence = bytes(
            (0x04, 0x45, 0x0D, 64, 0xE1, 0xE2, 0x01, 0xE3, 0x17)
        )
        track, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "test",
            monomode_ties=True,
        )
        note_ons = [
            (tick, message)
            for tick, _, message in track.events
            if message[0] == 0x90
        ]
        note_offs = [
            (tick, message)
            for tick, _, message in track.events
            if message[0] == 0x80
        ]
        pitch_bends = [
            message for _, _, message in track.events if message[0] == 0xE0
        ]

        self.assertEqual(len(note_ons), 3)
        self.assertEqual(len(note_offs), 3)
        self.assertEqual(note_offs[0][0], note_ons[1][0])
        self.assertEqual(note_offs[1][0], note_ons[2][0])
        self.assertFalse(pitch_bends)

    def test_midi_channel_modes_follow_monomode_setting(self) -> None:
        monomode_file = convert_to_midi.midi_file([], [], "Mono", monomode=True)
        polymode_file = convert_to_midi.midi_file([], [], "Poly", monomode=False)

        for channel in range(16):
            mono_message = bytes((0xB0 | channel, 0x7E, 0x00))
            poly_message = bytes((0xB0 | channel, 0x7F, 0x00))
            self.assertIn(mono_message, monomode_file)
            self.assertNotIn(poly_message, monomode_file)
            self.assertIn(poly_message, polymode_file)
            self.assertNotIn(mono_message, polymode_file)


class MidiDtrackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.xml_path = Path(__file__).parent / "games" / "xmcota.xml"
        self.metadata = convert_to_midi.read_game_metadata(self.xml_path)

    def test_dtrack_mappings_are_scoped_to_song_and_track(self) -> None:
        source_programs = {
            (1, 90),
            (1, 9),
            (0, 120),
            (1, 25),
            (1, 0),
            (1, 2),
            (0, 119),
        }
        self.assertEqual(
            set(self.metadata.track_program_dtracks[(0x19, 0)]),
            source_programs,
        )
        self.assertEqual(
            set(self.metadata.track_program_dtracks[(0x19, 13)]),
            source_programs,
        )
        self.assertEqual(
            self.metadata.track_program_dtracks[(0x19, 0)][(1, 90)],
            convert_to_midi.DTrackMapping(note=0, target_program=0),
        )
        self.assertEqual(
            self.metadata.track_program_dtracks[(0x19, 0)][(1, 9)],
            convert_to_midi.DTrackMapping(note=1, target_program=0),
        )
        self.assertEqual(
            self.metadata.track_program_dtracks[(0x19, 0)][(0, 119)],
            convert_to_midi.DTrackMapping(note=6, target_program=0),
        )
        self.assertEqual(
            self.metadata.track_program_dtracks[(0x19, 13)][(1, 90)],
            convert_to_midi.DTrackMapping(note=0, target_program=1),
        )
        self.assertNotIn((0x19, 1), self.metadata.track_program_dtracks)
        self.assertNotIn((0x18, 0), self.metadata.track_program_dtracks)
        self.assertEqual(self.metadata.program_rules_for_track(0x19, 1)[1], {})

    def test_dtrack_program_uses_mapped_bank_program_and_note(self) -> None:
        transposes, dtracks = self.metadata.program_rules_for_track(0x19, 0)
        track, _ = convert_to_midi.decode_track(
            bytes((0x08, 0xDA, 0x45, 0x17)),
            0,
            0,
            "dtrack",
            program_transposes=transposes,
            program_dtracks=dtracks,
        )

        messages = [message for _, _, message in track.events]
        self.assertIn(bytes((0xB0, 0, 125)), messages)
        self.assertIn(bytes((0xB0, 32, 0)), messages)
        self.assertIn(bytes((0xC0, 0)), messages)
        self.assertIn(bytes((0x90, 0, convert_to_midi.NOTE_VELOCITY)), messages)
        self.assertIn(bytes((0x80, 0, 0)), messages)

        _, track_14_dtracks = self.metadata.program_rules_for_track(0x19, 13)
        track_14, _ = convert_to_midi.decode_track(
            bytes((0x08, 0xDA, 0x45, 0x17)),
            0,
            13,
            "dtrack 14",
            program_dtracks=track_14_dtracks,
        )
        track_14_messages = [message for _, _, message in track_14.events]
        self.assertIn(bytes((0xC0 | 13, 1)), track_14_messages)
        self.assertIn(bytes((0x90 | 13, 0, convert_to_midi.NOTE_VELOCITY)), track_14_messages)

    def test_dtrack_to_program_is_used_for_program_change(self) -> None:
        with TemporaryDirectory() as temp_dir:
            xml_path = Path(temp_dir) / "xmcota.xml"
            xml_path.write_text(
                self.xml_path.read_text(encoding="utf-8").replace(
                    'note="0" to="0"',
                    'note="0" to="7"',
                    1,
                ),
                encoding="utf-8",
            )
            metadata = convert_to_midi.read_game_metadata(xml_path)

        dtracks = metadata.track_program_dtracks[(0x19, 0)]
        track, _ = convert_to_midi.decode_track(
            bytes((0x08, 0xDA, 0x45, 0x17)),
            0,
            0,
            "dtrack",
            program_dtracks=dtracks,
        )

        self.assertIn(
            bytes((0xC0, 7)),
            [message for _, _, message in track.events],
        )

    def test_dtrack_keeps_channel_volume_fixed_and_uses_note_velocity(self) -> None:
        _, dtracks = self.metadata.program_rules_for_track(0x19, 0)
        sequence = bytes(
            (0x08, 0xDA, 0x1C, 127, 0x45, 0x08, 24, 0x45, 0x17)
        )
        track, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "dtrack volume",
            program_dtracks=dtracks,
        )

        volume_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 7
        ]
        expression_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 11
        ]
        note_velocities = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0x90
        ]

        self.assertTrue(volume_values)
        self.assertTrue(all(value == 127 for value in volume_values))
        self.assertIn(127, expression_values)
        self.assertIn(0, expression_values)
        self.assertTrue(
            all(
                message[2] == 127
                for tick, _, message in track.events
                if tick == 0 and message[0] == 0xB0 and message[1] == 11
            )
        )
        self.assertTrue(
            any(
                tick > 0 and message[1] == 11 and message[2] == 0
                for tick, _, message in track.events
                if message[0] == 0xB0
            )
        )
        self.assertEqual(note_velocities, [0, 127])

    def test_dtrack_note_and_target_program_ranges_are_validated(self) -> None:
        for invalid_attribute, value, message in (
            ("note", "128", "drum-map note"),
            ("to", "128", "drum-map 'to' program"),
        ):
            with self.subTest(attribute=invalid_attribute), TemporaryDirectory() as temp_dir:
                invalid_xml = Path(temp_dir) / "xmcota.xml"
                invalid_xml.write_text(
                    self.xml_path.read_text(encoding="utf-8").replace(
                        f'{invalid_attribute}="0"',
                        f'{invalid_attribute}="{value}"',
                        1,
                    ),
                    encoding="utf-8",
                )

                with self.assertRaisesRegex(ValueError, message):
                    convert_to_midi.read_game_metadata(invalid_xml)

    def test_legacy_dtruck_attribute_is_rejected_with_migration_hint(self) -> None:
        with TemporaryDirectory() as temp_dir:
            invalid_xml = Path(temp_dir) / "xmcota.xml"
            invalid_xml.write_text(
                self.xml_path.read_text(encoding="utf-8").replace(
                    '<drum-map prg="90" bank="1" note="0" to="0" />',
                    '<transpose prg="90" bank="1" value="0" dtruck="0" />',
                    1,
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "use a <drum-map> element"):
                convert_to_midi.read_game_metadata(invalid_xml)


class ForeverLoopTests(unittest.TestCase):
    def test_forever_loop_after_counted_loop_is_detected(self) -> None:
        sequence = bytes((0x21, 0x0E, 2, 4, 0x16, 0xFF, 0xF9))

        track, _ = convert_to_midi.decode_track(sequence, 0, 0, "test")

        self.assertTrue(track.has_forever_loop)

    def test_forever_loop_stretches_to_stop_tick(self) -> None:
        sequence = bytes((0x21, 0x0E, 2, 4, 0x16, 0xFF, 0xF9))

        measured, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "measured",
        )
        stretched, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "stretched",
            stop_tick=20,
        )

        measured_notes = [
            tick
            for tick, _, message in measured.events
            if message[0] == 0x90
        ]
        stretched_notes = [
            tick
            for tick, _, message in stretched.events
            if message[0] == 0x90
        ]

        self.assertGreater(len(stretched_notes), len(measured_notes))
        self.assertEqual(stretched_notes[-1], 18)


class TitleTimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.xml_path = Path(__file__).parent / "games" / "xmcota.xml"

    def test_title_time_is_parsed_as_seconds(self) -> None:
        metadata = convert_to_midi.read_game_metadata(self.xml_path)

        self.assertEqual(metadata.title_times[0x07], 124.0)

    def test_invalid_title_time_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            invalid_xml = Path(temp_dir) / "xmcota.xml"
            invalid_xml.write_text(
                self.xml_path.read_text(encoding="utf-8").replace(
                    'time="2:04"', 'time="2:04:00"'
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "time.*M:SS"):
                convert_to_midi.read_game_metadata(invalid_xml)

    def test_seconds_to_tick_uses_tempo_events(self) -> None:
        target_tick = convert_to_midi.seconds_to_tick(
            2.0,
            [(0, 500_000)],
        )

        self.assertEqual(target_tick, 192)

    def test_midi_file_adds_gm_master_volume_fade(self) -> None:
        midi = convert_to_midi.midi_file(
            [],
            [],
            "Time Test",
            target_seconds=10.0,
        )

        self.assertIn(
            b"\x83\x60\xF0\x07\x7F\x7F\x04\x01\x00\x7F\xF7",
            midi,
        )
        self.assertIn(b"\xF0\x07\x7F\x7F\x04\x01\x00\x00\xF7", midi)
        self.assertNotIn(bytes((0xB7, 7, 0)), midi)
        self.assertNotIn(bytes((0xB7, 11, 0)), midi)

    def test_midi_file_only_fades_when_title_time_is_set(self) -> None:
        midi = convert_to_midi.midi_file([], [], "No Fade")

        self.assertNotIn(b"\xF0\x07\x7F\x7F\x04\x01\x00\x00\xF7", midi)

    def test_midi_file_marks_declared_time_as_end(self) -> None:
        midi = convert_to_midi.midi_file(
            [],
            [],
            "Time Test",
            target_seconds=10.0,
        )

        self.assertIn(b"\xFF\x06\x00", midi)


class ProgramModulationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.metadata = convert_to_midi.read_game_metadata(
            Path(__file__).parent / "games" / "xmcota.xml"
        )
        self.sequence = bytes((0x08, 24, 0x1B, 30, 0x04, 5, 0xE1, 0x17))

    def test_all_sound_off_is_emitted_on_program_change(self) -> None:
        track, _ = convert_to_midi.decode_track(
            bytes((0x08, 24, 0x17)),
            0,
            0,
            "all sound off",
            all_sound_off=True,
        )

        self.assertIn(
            bytes((0xB0, 120, 0)),
            [message for _, _, message in track.events],
        )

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
                self.assertEqual(expression_values, [127, 103, 68])

    def test_default_attenuates_hard_pan(self) -> None:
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

        self.assertEqual(expression_values, [127, 111])


class VolumeGammaTests(unittest.TestCase):
    def test_fixed_expression_moves_volume_to_velocity(self) -> None:
        track, _ = convert_to_midi.decode_track(
            bytes((0x1C, 63, 0x04, 5, 0xE1, 0x17)),
            0,
            0,
            "fixed",
            fixed_expression=True,
        )

        expression_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 11
        ]
        note_velocities = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0x90
        ]

        self.assertEqual(expression_values, [127])
        self.assertEqual(note_velocities, [84])

    def test_default_gamma_corrects_expression_and_gamma_one_preserves_it(self) -> None:
        sequence = bytes((0x1C, 63, 0x17))

        corrected, _ = convert_to_midi.decode_track(sequence, 0, 0, "corrected")
        unchanged, _ = convert_to_midi.decode_track(
            sequence,
            0,
            0,
            "unchanged",
            volume_gamma=1.0,
        )

        corrected_expression = [
            message[2]
            for _, _, message in corrected.events
            if message[0] == 0xB0 and message[1] == 11
        ]
        unchanged_expression = [
            message[2]
            for _, _, message in unchanged.events
            if message[0] == 0xB0 and message[1] == 11
        ]

        self.assertEqual(corrected_expression, [127, 84])
        self.assertEqual(unchanged_expression, [127, 64])

    def test_zero_expression_stays_zero(self) -> None:
        track, _ = convert_to_midi.decode_track(
            bytes((0x1C, 127, 0x17)),
            0,
            0,
            "silent",
        )

        expression_values = [
            message[2]
            for _, _, message in track.events
            if message[0] == 0xB0 and message[1] == 11
        ]

        self.assertEqual(expression_values[-1], 0)

    def test_gamma_must_be_positive_and_finite(self) -> None:
        for gamma in (0.0, -0.5, float("inf"), float("nan")):
            with self.subTest(gamma=gamma):
                with self.assertRaisesRegex(ValueError, "volume gamma"):
                    convert_to_midi.decode_track(
                        bytes((0x17,)),
                        0,
                        0,
                        "invalid gamma",
                        volume_gamma=gamma,
                    )


class MidiTrackCompressionTests(unittest.TestCase):
    def test_volume_expression_precede_program_change_at_same_tick(self) -> None:
        track = convert_to_midi.make_midi_track(
            [
                (10, 2, bytes((0xC0, 26))),
                (10, 1, bytes((0xB0, 32, 2))),
                (10, 0, bytes((0xB0, 11, 80))),
                (10, 0, bytes((0xB0, 7, 127))),
            ],
            "test",
        )

        payload = track[8:]
        volume_index = payload.find(bytes((0xB0, 7, 127)))
        expression_index = payload.find(bytes((0xB0, 11, 80)))
        bank_index = payload.find(bytes((0xB0, 32, 2)))
        program_index = payload.find(bytes((0xC0, 26)))

        self.assertGreaterEqual(volume_index, 0)
        self.assertGreater(expression_index, -1)
        self.assertLess(volume_index, bank_index)
        self.assertLess(expression_index, bank_index)
        self.assertGreater(program_index, bank_index)

    def test_last_expression_wins_at_same_tick(self) -> None:
        track = convert_to_midi.make_midi_track(
            [
                (10, 1, bytes((0xB0, 11, 80))),
                (10, 1, bytes((0xB0, 11, 60))),
                (10, 1, bytes((0xB0, 11, 40))),
            ],
            "test",
        )

        payload = track[8:]
        self.assertNotIn(bytes((0xB0, 11, 80)), payload)
        self.assertNotIn(bytes((0xB0, 11, 60)), payload)
        self.assertIn(bytes((0xB0, 11, 40)), payload)

    def test_last_volume_wins_at_same_tick_per_channel(self) -> None:
        track = convert_to_midi.make_midi_track(
            [
                (10, 1, bytes((0xB0, 7, 80))),
                (10, 1, bytes((0xB0, 7, 60))),
                (10, 1, bytes((0xB1, 7, 90))),
                (10, 1, bytes((0xB1, 7, 70))),
            ],
            "test",
        )

        payload = track[8:]
        self.assertNotIn(bytes((0xB0, 7, 80)), payload)
        self.assertIn(bytes((0xB0, 7, 60)), payload)
        self.assertNotIn(bytes((0xB1, 7, 90)), payload)
        self.assertIn(bytes((0xB1, 7, 70)), payload)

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

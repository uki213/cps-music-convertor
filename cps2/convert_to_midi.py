#!/usr/bin/env python3
"""Convert CPS-2 music sequences described by a game XML file to MIDI."""

from __future__ import annotations

import argparse
import csv
import math
import re
import struct
import wave
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
ROM_DIR = BASE_DIR / "roms"
MIDI_DIR = BASE_DIR / "midi"
WAV_DIR = BASE_DIR / "wav"
QSOUND_SAMPLE_RATE = 24038
SEQUENCE_TABLE = 0x9005
PPQN = 48
MUSIC_FRAME_RATE_HZ = 62.5
MAX_STEPS = 100_000
NOTE_VELOCITY = 127

DELTA_TABLE = (
    (2, 4, 8, 16, 32, 64, 128),
    (3, 6, 12, 24, 48, 96, 192),
    (0, 9, 18, 36, 72, 144, 0),
)
OCTAVE_TABLE = (0, 12, 24, 36, 48, 60, 72, 84, 24, 36, 48, 60, 72, 84, 96, 108)
VOLUME_TABLE = (
    0, 0xA, 0x18, 0x26, 0x34, 0x42, 0x51, 0x5F, 0x6E, 0x7D, 0x8C, 0x9B,
    0xAA, 0xBA, 0xC9, 0xD9, 0xE9, 0xF8, 0x109, 0x119, 0x129, 0x13A,
    0x14A, 0x15B, 0x16C, 0x17D, 0x18E, 0x1A0, 0x1B2, 0x1C3, 0x1D5,
    0x1E8, 0x1FC, 0x20D, 0x21F, 0x232, 0x245, 0x259, 0x26C, 0x280,
    0x294, 0x2A8, 0x2BD, 0x2D2, 0x2E7, 0x2FC, 0x311, 0x327, 0x33D,
    0x353, 0x36A, 0x381, 0x398, 0x3B0, 0x3C7, 0x3DF, 0x3F8, 0x411,
    0x42A, 0x443, 0x45D, 0x477, 0x492, 0x4AD, 0x4C8, 0x4E4, 0x501,
    0x51D, 0x53B, 0x558, 0x577, 0x596, 0x5B5, 0x5D5, 0x5F5, 0x616,
    0x638, 0x65A, 0x67D, 0x6A1, 0x6C5, 0x6EB, 0x711, 0x738, 0x75F,
    0x788, 0x7B2, 0x7DC, 0x808, 0x834, 0x862, 0x891, 0x8C2, 0x8F3,
    0x927, 0x95B, 0x991, 0x9C9, 0xA03, 0xA3F, 0xA7D, 0xABD, 0xAFF,
    0xB44, 0xB8C, 0xBD7, 0xC25, 0xC76, 0xCCC, 0xD26, 0xD85, 0xDE9,
    0xE53, 0xEC4, 0xF3C, 0xFBD, 0x1048, 0x10DF, 0x1184, 0x123A,
    0x1305, 0x13EA, 0x14F1, 0x1625, 0x179B, 0x1974, 0x1BFB, 0x1FFD,
)
MODULATION_DEPTH_VALUES = (32, 65, 127)
DEFAULT_LFO_RATE_INDEX = 100

# CPSCommon.h lookup tables; command bytes index all 128 entries.
VIBRATO_DEPTH_UNITS = (
    0x000, 0x00C, 0x00D, 0x00E, 0x00E, 0x00F, 0x010, 0x011,
    0x012, 0x012, 0x013, 0x014, 0x015, 0x016, 0x016, 0x017,
    0x018, 0x019, 0x01A, 0x01C, 0x01D, 0x01F, 0x020, 0x022,
    0x024, 0x025, 0x027, 0x029, 0x02A, 0x02C, 0x02D, 0x02F,
    0x031, 0x032, 0x034, 0x038, 0x03B, 0x03E, 0x041, 0x045,
    0x048, 0x04B, 0x04E, 0x052, 0x055, 0x058, 0x05B, 0x05F,
    0x062, 0x065, 0x06A, 0x072, 0x07A, 0x082, 0x08A, 0x092,
    0x09A, 0x0A2, 0x0AA, 0x0B2, 0x0BA, 0x0C2, 0x0CA, 0x0D2,
    0x0DA, 0x0E2, 0x0EA, 0x0F2, 0x0FA, 0x104, 0x114, 0x124,
    0x134, 0x144, 0x154, 0x164, 0x174, 0x184, 0x194, 0x1A4,
    0x1B4, 0x1C4, 0x1D4, 0x1E4, 0x1F4, 0x208, 0x228, 0x248,
    0x268, 0x288, 0x2A8, 0x2C8, 0x2E8, 0x308, 0x328, 0x348,
    0x368, 0x388, 0x3A8, 0x3C8, 0x3E8, 0x410, 0x450, 0x490,
    0x4D0, 0x510, 0x550, 0x590, 0x5D0, 0x610, 0x650, 0x690,
    0x6D0, 0x710, 0x750, 0x790, 0x7D0, 0x828, 0x888, 0x8E8,
    0x948, 0x9A8, 0xA08, 0xA68, 0xAC8, 0xB28, 0xB88, 0xBE8,
)
LFO_RATE_UNITS = (
    0x0000, 0x0118, 0x0126, 0x0133, 0x0142, 0x0150, 0x015D, 0x016C,
    0x0179, 0x0187, 0x0196, 0x01A3, 0x01B1, 0x01C0, 0x01DB, 0x01F7,
    0x0213, 0x022F, 0x024B, 0x0267, 0x0283, 0x029F, 0x02BB, 0x02D7,
    0x02F3, 0x030F, 0x032B, 0x0347, 0x0363, 0x037F, 0x03B7, 0x03EF,
    0x0427, 0x045F, 0x0496, 0x04CF, 0x0506, 0x053E, 0x0576, 0x05AE,
    0x05E6, 0x061E, 0x0656, 0x068E, 0x06C6, 0x06FE, 0x076E, 0x07DE,
    0x084D, 0x08BD, 0x092D, 0x099D, 0x0A0D, 0x0A7D, 0x0AEC, 0x0B5C,
    0x0BCC, 0x0C3C, 0x0CAC, 0x0D1C, 0x0D8C, 0x0DFB, 0x0EDB, 0x0FBB,
    0x109B, 0x117A, 0x125A, 0x133A, 0x141A, 0x14F9, 0x15D9, 0x16B9,
    0x1799, 0x1878, 0x1958, 0x1A38, 0x1B17, 0x1BF7, 0x1DB6, 0x1F76,
    0x2135, 0x22F5, 0x24B4, 0x2674, 0x2833, 0x29F3, 0x2BB2, 0x2D71,
    0x2F31, 0x30F0, 0x32B0, 0x346F, 0x362F, 0x37EE, 0x3B6D, 0x3EEC,
    0x426B, 0x45EA, 0x4969, 0x4CE8, 0x5066, 0x53E5, 0x5764, 0x5AE3,
    0x5E62, 0x61E1, 0x6550, 0x68DE, 0x6C5E, 0x6FDC, 0x76DA, 0x7DD8,
    0x84D6, 0x8BD3, 0x92D1, 0x99CF, 0xA0CD, 0xA7CB, 0xAEC8, 0xB5C6,
    0xBCC4, 0xC3C2, 0xCABF, 0xD1BD, 0xD8BB, 0xDFB9, 0xEDB4, 0xFBB0,
)


@dataclass
class Track:
    name: str
    channel: int
    events: list[tuple[int, int, bytes]] = field(default_factory=list)
    note_count: int = 0
    global_transpose_events: list[tuple[int, int]] = field(default_factory=list)
    has_forever_loop: bool = False

    def add(self, tick: int, priority: int, payload: bytes) -> None:
        self.events.append((tick, priority, payload))


@dataclass(frozen=True)
class DTrackMapping:
    note: int
    target_program: int


@dataclass
class MidiRules:
    transposes: dict[tuple[int, int], int] = field(default_factory=dict)
    dtracks: dict[tuple[int, int], DTrackMapping] = field(default_factory=dict)
    fixed_expression: bool | None = None
    all_sound_off: bool | None = None
    modulation: dict[tuple[int, int] | None, bool] = field(default_factory=dict)
    modulation_advance: dict[tuple[int, int] | None, int] = field(default_factory=dict)
    pitch_bend_advance: dict[tuple[int, int] | None, int] = field(default_factory=dict)


@dataclass(frozen=True)
class GameMetadata:
    archive: str
    name: str
    code_roms: tuple[tuple[int, str], ...]
    pcm_roms: tuple[tuple[int, str], ...]
    titles: dict[int, str]
    title_times: dict[int, float]
    monomode_titles: frozenset[int]
    fixed_expression_tracks: dict[int, frozenset[int]]
    all_sound_off_tracks: dict[int, frozenset[int]]
    track_program_transposes: dict[tuple[int, int], dict[tuple[int, int], int]]
    track_program_dtracks: dict[
        tuple[int, int], dict[tuple[int, int], DTrackMapping]
    ]
    program_transposes: dict[tuple[int, int], int]
    program_modulation_enabled: dict[tuple[int, int], bool]
    program_modulation_advance_ms: dict[tuple[int, int], int]
    global_modulation_enabled: bool | None
    global_modulation_advance_ms: int | None
    program_pitch_bend_advance_ms: dict[tuple[int, int], int]
    global_pitch_bend_advance_ms: int | None
    instrument_table_offset: int | None
    instrument_banks: int | None
    instrument_table_format: str
    sample_table_offset: int | None
    sample_table_length: int | None
    midi_rules: MidiRules
    title_rules: dict[int, MidiRules]
    track_rules: dict[tuple[int, int | None], MidiRules]

    def rules_for_track(self, song_code: int, track_slot: int) -> MidiRules:
        result = MidiRules()
        for rules in (
            self.midi_rules,
            self.title_rules.get(song_code),
            self.track_rules.get((song_code, None)),
            self.track_rules.get((song_code, track_slot)),
        ):
            if rules is None:
                continue
            result.transposes.update(rules.transposes)
            result.dtracks.update(rules.dtracks)
            if rules.fixed_expression is not None:
                result.fixed_expression = rules.fixed_expression
            if rules.all_sound_off is not None:
                result.all_sound_off = rules.all_sound_off
            for name in ("modulation", "modulation_advance", "pitch_bend_advance"):
                destination = getattr(result, name)
                source = getattr(rules, name)
                if None in source:
                    destination.clear()
                destination.update(source)
        return result

    def program_rules_for_track(
        self,
        song_code: int,
        track_slot: int,
    ) -> tuple[
        dict[tuple[int, int], int],
        dict[tuple[int, int], DTrackMapping],
    ]:
        rules = self.rules_for_track(song_code, track_slot)
        return rules.transposes, rules.dtracks


@dataclass(frozen=True)
class QSoundSample:
    bank: int
    start: int
    loop: int
    end: int
    unity_key: int


def parse_midi_rules(elements: list[ET.Element], xml_path: Path) -> MidiRules:
    rules = MidiRules()

    def key_for(element: ET.Element, optional: bool = False) -> tuple[int, int] | None:
        bank, program = element.get("bank"), element.get("prg")
        if bank is None and program is None and optional:
            return None
        try:
            key = (int(bank or "", 0), int(program or "", 0))
        except ValueError as error:
            raise ValueError(f"invalid MIDI {element.tag} bank or prg in {xml_path}") from error
        if not 0 <= key[0] <= 3 or not 0 <= key[1] <= 127:
            raise ValueError(f"MIDI {element.tag} bank or prg is out of range in {xml_path}")
        return key

    def add(mapping: dict, key: object, value: object, name: str) -> None:
        if key in mapping:
            raise ValueError(f"duplicate MIDI {name} in {xml_path}")
        mapping[key] = value

    def boolean(value: str | None, name: str) -> bool:
        normalized = (value or "").strip().lower()
        if normalized not in ("true", "false"):
            raise ValueError(f"invalid {name} value {value!r} in {xml_path}")
        return normalized == "true"

    def number(element: ET.Element, name: str, minimum: int, maximum: int) -> int:
        value = element.get(name)
        try:
            parsed = int(value or "", 0)
        except ValueError as error:
            raise ValueError(f"invalid MIDI {element.tag} {name} in {xml_path}") from error
        if not minimum <= parsed <= maximum:
            raise ValueError(f"MIDI {element.tag} {name} is out of range in {xml_path}")
        return parsed

    def advance_time(element: ET.Element) -> int:
        value = element.get("advance-time")
        try:
            parsed = int(value or "", 10)
        except ValueError as error:
            raise ValueError(f"invalid MIDI {element.tag} advance-time in {xml_path}") from error
        if parsed <= 0:
            raise ValueError(f"MIDI {element.tag} advance-time must be positive in {xml_path}")
        return parsed

    for parent in elements:
        for element in parent:
            tag = element.tag
            if tag == "transpose":
                key = key_for(element)
                assert key is not None
                if element.get("dtruck") is not None:
                    raise ValueError(f"'dtruck' is no longer supported in {xml_path}; use a <drum-map> element")
                add(rules.transposes, key, number(element, "value", -127, 127), tag)
                if element.get("modulation") is not None:
                    add(rules.modulation, key, boolean(element.get("modulation"), tag), tag)
                    if element.get("advance-time") is not None:
                        add(rules.modulation_advance, key, advance_time(element), tag)
            elif tag == "drum-map":
                key = key_for(element)
                assert key is not None
                mapping = DTrackMapping(number(element, "note", 0, 127), number(element, "to", 0, 127))
                add(rules.dtracks, key, mapping, tag)
            elif tag in ("expression", "program-change-all-sound-off"):
                attribute = "fixed_expression" if tag == "expression" else "all_sound_off"
                if getattr(rules, attribute) is not None:
                    raise ValueError(f"duplicate MIDI {tag} in {xml_path}")
                setattr(rules, attribute, boolean(element.get("fixed" if tag == "expression" else "value"), tag))
            elif tag in ("modulation", "pitch-bend"):
                key = key_for(element, optional=True)
                value = element.get("value")
                advance = element.get("advance-time")
                if tag == "modulation" and value is not None:
                    add(rules.modulation, key, boolean(value, tag), tag)
                if advance is not None:
                    target = rules.modulation_advance if tag == "modulation" else rules.pitch_bend_advance
                    add(target, key, advance_time(element), tag)
                if advance is None and (tag == "pitch-bend" or value is None):
                    raise ValueError(f"empty MIDI {tag} entry in {xml_path}")
    return rules


def read_game_metadata(xml_path: Path) -> GameMetadata:
    root = ET.parse(xml_path).getroot()
    if root.tag != "game":
        raise ValueError(f"expected a <game> root in {xml_path}")
    for old_name, new_name in (
        ("dtrack", "drum-map"),
        ("all-sound-off", "program-change-all-sound-off"),
    ):
        if next(root.iter(old_name), None) is not None:
            raise ValueError(
                f"<{old_name}> is no longer supported in {xml_path}; use <{new_name}>"
            )
    driver = root.find("driver")
    if driver is None or driver.get("type", "").lower() != "cps2":
        raise ValueError(f"{xml_path} does not describe a CPS-2 game")

    romlist = root.find("romlist")
    if romlist is None:
        raise ValueError(f"missing <romlist> in {xml_path}")
    archive = romlist.get("archive", "").strip()
    if not archive or archive in (".", "..") or Path(archive).name != archive:
        raise ValueError(f"invalid ROM archive name in {xml_path}")

    code_roms: list[tuple[int, str]] = []
    pcm_roms: list[tuple[int, str]] = []
    for rom in romlist.findall("rom"):
        rom_type = rom.get("type")
        if rom_type not in ("code", "pcm"):
            continue
        filename = (rom.text or "").strip()
        try:
            offset = int(rom.get("offset", ""), 0)
        except ValueError as error:
            raise ValueError(f"invalid {rom_type} ROM offset for {filename!r}") from error
        if not filename or Path(filename).name != filename or offset < 0:
            raise ValueError(f"invalid {rom_type} ROM entry in {xml_path}")
        (code_roms if rom_type == "code" else pcm_roms).append((offset, filename))
    if not code_roms:
        raise ValueError(f"no <rom type=\"code\"> entries in {xml_path}")

    table_attributes = {
        "instrument-table": "instrument_table_offset",
        "instrument-banks": "instrument_banks",
        "sample-table": "sample_table_offset",
        "sample-table-length": "sample_table_length",
    }
    table_values: dict[str, int | None] = {field_name: None for field_name in table_attributes.values()}
    provided_attributes = [attribute for attribute in table_attributes if romlist.get(attribute) is not None]
    if provided_attributes and len(provided_attributes) != len(table_attributes):
        raise ValueError(f"instrument and sample table attributes must be provided together in {xml_path}")
    for attribute, field_name in table_attributes.items():
        value = romlist.get(attribute)
        if value is None:
            continue
        try:
            table_values[field_name] = int(value, 0)
        except ValueError as error:
            raise ValueError(f"invalid {attribute!r} value {value!r} in {xml_path}") from error
    instrument_banks = table_values["instrument_banks"]
    instrument_table_format = romlist.get("instrument-table-format", "linear").strip().lower()
    if instrument_table_format not in ("linear", "pointers"):
        raise ValueError(
            f"unsupported instrument-table-format {instrument_table_format!r} in {xml_path}"
        )
    sample_table_length = table_values["sample_table_length"]
    if instrument_banks is not None and instrument_banks <= 0:
        raise ValueError(f"'instrument-banks' must be positive in {xml_path}")
    if sample_table_length is not None and (
        sample_table_length <= 0 or sample_table_length % 8
    ):
        raise ValueError(f"'sample-table-length' must be a positive multiple of 8 in {xml_path}")

    titles_element = root.find("titlelist")
    if titles_element is None:
        raise ValueError(f"missing <titlelist> in {xml_path}")
    titles: dict[int, str] = {}
    title_times: dict[int, float] = {}
    monomode_titles: set[int] = set()
    fixed_expression_tracks: dict[int, frozenset[int]] = {}
    all_sound_off_tracks: dict[int, frozenset[int]] = {}
    track_program_transposes: dict[tuple[int, int], dict[tuple[int, int], int]] = {}
    track_program_dtracks: dict[
        tuple[int, int], dict[tuple[int, int], DTrackMapping]
    ] = {}
    for title in titles_element.findall("title"):
        code_text = title.get("code", "")
        try:
            code = int(code_text, 0)
        except ValueError as error:
            raise ValueError(f"invalid song code {code_text!r} in {xml_path}") from error
        name = (title.text or "").strip()
        if not 0 <= code <= 0xFF or code in titles or not name:
            raise ValueError(f"duplicate or empty song title for code {code_text!r}")
        time_text = title.get("time")
        if time_text is not None:
            parts = time_text.strip().split(":")
            if len(parts) != 2 or not all(part.isdigit() for part in parts):
                raise ValueError(
                    f"invalid time {time_text!r} for song code {code_text!r}; "
                    "use M:SS"
                )
            minutes, seconds = int(parts[0]), int(parts[1])
            if seconds >= 60:
                raise ValueError(
                    f"invalid time {time_text!r} for song code {code_text!r}; "
                    "seconds must be between 00 and 59"
                )
            title_times[code] = minutes * 60 + seconds
        monomode_value = title.get("monomode", "false").strip().lower()
        if monomode_value not in ("true", "false"):
            raise ValueError(
                f"invalid monomode value {monomode_value!r} for song code {code_text!r} "
                f"in {xml_path}"
            )
        if monomode_value == "true":
            monomode_titles.add(code)
        fixed_tracks: set[int] = set()
        all_sound_off_tracks_for_title: set[int] = set()
        for track_element in title.findall("track"):
            track_text = track_element.get("no")
            if track_text is None:
                track_slots = set(range(16))
            else:
                try:
                    track_no = int(track_text, 0)
                except ValueError as error:
                    raise ValueError(
                        f"invalid track number {track_text!r} for song code {code_text!r}"
                    ) from error
                if not 1 <= track_no <= 16:
                    raise ValueError(
                        f"invalid track number {track_text!r} for song code {code_text!r}"
                    )
                track_slots = {track_no - 1}
            expression_element = track_element.find("expression")
            if expression_element is not None:
                fixed_value = expression_element.get("fixed", "").strip().lower()
                if fixed_value not in ("true", "false"):
                    raise ValueError(
                        f"invalid fixed expression value {fixed_value!r} for "
                        f"track {track_text!r} in song code {code_text!r}"
                    )
                if fixed_value == "true":
                    fixed_tracks.update(track_slots)
            all_sound_off_element = track_element.find("program-change-all-sound-off")
            if all_sound_off_element is not None:
                all_sound_off_value = all_sound_off_element.get("value", "").strip().lower()
                if all_sound_off_value not in ("true", "false"):
                    raise ValueError(
                        f"invalid program-change-all-sound-off value {all_sound_off_value!r} for "
                        f"track {track_text!r} in song code {code_text!r}"
                    )
                if all_sound_off_value == "true":
                    all_sound_off_tracks_for_title.update(track_slots)
            for transpose_element in track_element.findall("transpose"):
                try:
                    bank = int(transpose_element.get("bank", ""), 0)
                    program = int(transpose_element.get("prg", ""), 0)
                    transpose = int(transpose_element.get("value", ""), 0)
                except ValueError as error:
                    raise ValueError(
                        f"invalid MIDI transpose entry for track {track_text!r} "
                        f"in song code {code_text!r}"
                    ) from error
                if (
                    not 0 <= bank <= 3
                    or not 0 <= program <= 127
                    or not -127 <= transpose <= 127
                ):
                    raise ValueError(
                        f"MIDI transpose bank, prg, or value is out of range for "
                        f"track {track_text!r} in song code {code_text!r}"
                    )
                if transpose_element.get("dtruck") is not None:
                    raise ValueError(
                        f"'dtruck' is no longer supported for track {track_text!r} "
                        f"in song code {code_text!r}; use a <drum-map> element"
                    )
                key = (bank, program)
                for track_slot in track_slots:
                    track_key = (code, track_slot)
                    transpose_rules = track_program_transposes.setdefault(track_key, {})
                    transpose_rules[key] = transpose
            for dtrack_element in track_element.findall("drum-map"):
                try:
                    bank = int(dtrack_element.get("bank", ""), 0)
                    program = int(dtrack_element.get("prg", ""), 0)
                    note = int(dtrack_element.get("note", ""), 0)
                    target_program = int(dtrack_element.get("to", ""), 0)
                except ValueError as error:
                    raise ValueError(
                        f"invalid MIDI drum-map entry for track {track_text!r} "
                        f"in song code {code_text!r}"
                    ) from error
                if not 0 <= bank <= 3 or not 0 <= program <= 127:
                    raise ValueError(
                        f"MIDI drum-map bank or prg is out of range for track "
                        f"{track_text!r} in song code {code_text!r}"
                    )
                if not 0 <= note <= 127:
                    raise ValueError(
                        f"MIDI drum-map note is out of range for track "
                        f"{track_text!r} in song code {code_text!r}"
                    )
                if not 0 <= target_program <= 127:
                    raise ValueError(
                        f"MIDI drum-map 'to' program is out of range for track "
                        f"{track_text!r} in song code {code_text!r}"
                    )
                key = (bank, program)
                for track_slot in track_slots:
                    track_key = (code, track_slot)
                    dtrack_rules = track_program_dtracks.setdefault(track_key, {})
                    dtrack_rules[key] = DTrackMapping(note, target_program)
        if fixed_tracks:
            fixed_expression_tracks[code] = frozenset(fixed_tracks)
        if all_sound_off_tracks_for_title:
            all_sound_off_tracks[code] = frozenset(all_sound_off_tracks_for_title)
        titles[code] = name
    if not titles:
        raise ValueError(f"no <title> entries in {xml_path}")

    program_transposes: dict[tuple[int, int], int] = {}
    midi_element = root.find("midi")
    if midi_element is not None:
        for transpose_element in midi_element.findall("transpose"):
            try:
                bank = int(transpose_element.get("bank", ""), 0)
                program = int(transpose_element.get("prg", ""), 0)
                transpose = int(transpose_element.get("value", ""), 0)
            except ValueError as error:
                raise ValueError(f"invalid MIDI transpose entry in {xml_path}") from error
            if not 0 <= bank <= 3 or not 0 <= program <= 127 or not -127 <= transpose <= 127:
                raise ValueError(f"MIDI transpose bank, prg, or value is out of range in {xml_path}")
            if transpose_element.get("dtruck") is not None:
                raise ValueError(
                    f"'dtruck' is no longer supported in {xml_path}; use a <drum-map> element"
                )
            key = (bank, program)
            if key in program_transposes:
                raise ValueError(
                    f"duplicate MIDI transpose for bank {bank}, prg {program} in {xml_path}"
                )
            program_transposes[key] = transpose

    program_modulation_enabled: dict[tuple[int, int], bool] = {}
    program_modulation_advance_ms: dict[tuple[int, int], int] = {}
    program_pitch_bend_advance_ms: dict[tuple[int, int], int] = {}
    global_modulation_enabled: bool | None = None
    global_modulation_advance_ms: int | None = None
    global_pitch_bend_advance_ms: int | None = None
    if midi_element is not None:
        def parse_modulation_advance(element: ET.Element) -> int | None:
            advance_time = element.get("advance-time")
            if advance_time is None:
                return None
            try:
                advance_ms = int(advance_time.strip(), 10)
            except ValueError as error:
                raise ValueError(
                    f"invalid MIDI modulation advance-time {advance_time!r} in {xml_path}"
                ) from error
            if advance_ms <= 0:
                raise ValueError(
                    f"MIDI modulation advance-time must be positive in {xml_path}"
                )
            return advance_ms

        def parse_modulation_value(value: str) -> bool:
            normalized_value = value.strip().lower()
            if normalized_value not in ("true", "false"):
                raise ValueError(
                    f"invalid MIDI modulation value {value!r} in {xml_path}"
                )
            return normalized_value == "true"

        def add_modulation_rule(element: ET.Element, value: str) -> None:
            try:
                bank = int(element.get("bank", ""), 0)
                program = int(element.get("prg", ""), 0)
            except ValueError as error:
                raise ValueError(f"invalid MIDI modulation entry in {xml_path}") from error
            if not 0 <= bank <= 3 or not 0 <= program <= 127:
                raise ValueError(f"MIDI modulation bank or prg is out of range in {xml_path}")
            key = (bank, program)
            if value.strip() and key in program_modulation_enabled:
                raise ValueError(
                    f"duplicate MIDI modulation for bank {bank}, prg {program} in {xml_path}"
                )
            if value.strip():
                program_modulation_enabled[key] = parse_modulation_value(value)
            advance_ms = parse_modulation_advance(element)
            if advance_ms is not None:
                program_modulation_advance_ms[key] = advance_ms

        for transpose_element in midi_element.findall("transpose"):
            modulation_value = transpose_element.get("modulation")
            if modulation_value is not None:
                add_modulation_rule(transpose_element, modulation_value)
        for modulation_element in midi_element.findall("modulation"):
            bank_text = modulation_element.get("bank")
            program_text = modulation_element.get("prg")
            if bank_text is None and program_text is None:
                value = modulation_element.get("value")
                if value is not None:
                    if global_modulation_enabled is not None:
                        raise ValueError(
                            f"duplicate global MIDI modulation value in {xml_path}"
                        )
                    global_modulation_enabled = parse_modulation_value(value)
                advance_ms = parse_modulation_advance(modulation_element)
                if advance_ms is not None:
                    if global_modulation_advance_ms is not None:
                        raise ValueError(
                            f"duplicate global MIDI modulation advance-time in {xml_path}"
                        )
                    global_modulation_advance_ms = advance_ms
                if value is None and advance_ms is None:
                    raise ValueError(f"empty global MIDI modulation entry in {xml_path}")
                continue
            if bank_text is None or program_text is None:
                raise ValueError(f"incomplete MIDI modulation entry in {xml_path}")
            add_modulation_rule(modulation_element, modulation_element.get("value", ""))

        def add_pitch_bend_rule(element: ET.Element) -> None:
            advance_ms = parse_modulation_advance(element)
            if advance_ms is None:
                raise ValueError(
                    f"MIDI pitch-bend advance-time is required in {xml_path}"
                )
            bank_text = element.get("bank")
            program_text = element.get("prg")
            if bank_text is None and program_text is None:
                nonlocal global_pitch_bend_advance_ms
                if global_pitch_bend_advance_ms is not None:
                    raise ValueError(
                        f"duplicate global MIDI pitch-bend advance-time in {xml_path}"
                    )
                global_pitch_bend_advance_ms = advance_ms
                return
            if bank_text is None or program_text is None:
                raise ValueError(f"incomplete MIDI pitch-bend entry in {xml_path}")
            try:
                bank = int(bank_text, 0)
                program = int(program_text, 0)
            except ValueError as error:
                raise ValueError(f"invalid MIDI pitch-bend entry in {xml_path}") from error
            if not 0 <= bank <= 3 or not 0 <= program <= 127:
                raise ValueError(
                    f"MIDI pitch-bend bank or prg is out of range in {xml_path}"
                )
            key = (bank, program)
            if key in program_pitch_bend_advance_ms:
                raise ValueError(
                    f"duplicate MIDI pitch-bend for bank {bank}, prg {program} in {xml_path}"
                )
            program_pitch_bend_advance_ms[key] = advance_ms

        for pitch_bend_element in midi_element.findall("pitch-bend"):
            add_pitch_bend_rule(pitch_bend_element)

    midi_rules = parse_midi_rules([midi_element] if midi_element is not None else [], xml_path)
    title_rules: dict[int, MidiRules] = {}
    track_elements: dict[tuple[int, int | None], list[ET.Element]] = {}
    for title in titles_element.findall("title"):
        code = int(title.get("code", ""), 0)
        title_rules[code] = parse_midi_rules([title], xml_path)
        for track_element in title.findall("track"):
            track_no = track_element.get("no")
            slot = int(track_no, 0) - 1 if track_no is not None else None
            track_elements.setdefault((code, slot), []).append(track_element)
    track_rules = {
        key: parse_midi_rules(elements, xml_path)
        for key, elements in track_elements.items()
    }

    return GameMetadata(
        archive=archive,
        name=root.findtext("name", "").strip(),
        code_roms=tuple(code_roms),
        pcm_roms=tuple(pcm_roms),
        titles=titles,
        title_times=title_times,
        monomode_titles=frozenset(monomode_titles),
        fixed_expression_tracks=fixed_expression_tracks,
        all_sound_off_tracks=all_sound_off_tracks,
        track_program_transposes=track_program_transposes,
        track_program_dtracks=track_program_dtracks,
        program_transposes=program_transposes,
        program_modulation_enabled=program_modulation_enabled,
        program_modulation_advance_ms=program_modulation_advance_ms,
        global_modulation_enabled=global_modulation_enabled,
        global_modulation_advance_ms=global_modulation_advance_ms,
        program_pitch_bend_advance_ms=program_pitch_bend_advance_ms,
        global_pitch_bend_advance_ms=global_pitch_bend_advance_ms,
        instrument_table_offset=table_values["instrument_table_offset"],
        instrument_banks=instrument_banks,
        instrument_table_format=instrument_table_format,
        sample_table_offset=table_values["sample_table_offset"],
        sample_table_length=sample_table_length,
        midi_rules=midi_rules,
        title_rules=title_rules,
        track_rules=track_rules,
    )


def read_rom_file(archive: str, filename: str) -> bytes:
    """Read a single ROM, resolving it from the folder or a ZIP archive."""
    folder_path = ROM_DIR / archive / filename
    if folder_path.is_file():
        return folder_path.read_bytes()

    zip_path = ROM_DIR / f"{archive}.zip"
    if zip_path.is_file():
        candidates = (
            filename.replace("\\", "/"),
            f"{archive}/{filename}".replace("\\", "/"),
        )
        with zipfile.ZipFile(zip_path) as archive_file:
            names = set(archive_file.namelist())
            for name in candidates:
                if name in names:
                    return archive_file.read(name)

    raise FileNotFoundError(
        f"ROM not found: {folder_path} or {filename!r} in {zip_path}"
    )


def load_code_rom(metadata: GameMetadata) -> bytes:
    roms: list[tuple[int, bytes, str]] = []
    for offset, filename in sorted(metadata.code_roms):
        roms.append((offset, read_rom_file(metadata.archive, filename), filename))

    end = 0
    for offset, rom, filename in roms:
        if offset < end:
            raise ValueError(f"code ROM overlaps another ROM at offset 0x{offset:x}: {filename}")
        end = offset + len(rom)
    image = bytearray(b"\xff" * end)
    for rom_entry in roms:
        offset, rom = rom_entry[0], rom_entry[1]
        image[offset : offset + len(rom)] = rom
    return bytes(image)


def load_pcm_rom(metadata: GameMetadata) -> bytes:
    if not metadata.pcm_roms:
        raise ValueError(f"no <rom type=\"pcm\"> entries for archive {metadata.archive!r}")

    roms: list[tuple[int, bytes, str]] = []
    for offset, filename in sorted(metadata.pcm_roms):
        raw = read_rom_file(metadata.archive, filename)
        if len(raw) % 2:
            raise ValueError(
                f"PCM ROM size must be even for 16-bit word swap: {filename!r}"
            )
        swapped = bytearray(len(raw))
        swapped[0::2] = raw[1::2]
        swapped[1::2] = raw[0::2]
        roms.append((offset, bytes(swapped), filename))

    end = 0
    for offset, rom, filename in roms:
        if offset < end:
            raise ValueError(f"PCM ROM overlaps another ROM at offset 0x{offset:x}: {filename}")
        end = offset + len(rom)
    image = bytearray(b"\xff" * end)
    for rom_entry in roms:
        offset, rom = rom_entry[0], rom_entry[1]
        image[offset : offset + len(rom)] = rom
    return bytes(image)


def load_qsound_samples(data: bytes, metadata: GameMetadata) -> list[QSoundSample]:
    if (
        metadata.sample_table_offset is None
        or metadata.sample_table_length is None
    ):
        raise ValueError("PCM WAV extraction requires sample-table and sample-table-length XML attributes")
    sample_start = metadata.sample_table_offset
    sample_end = sample_start + metadata.sample_table_length
    if sample_end > len(data):
        raise ValueError("sample table extends past the code ROM image")
    return [
        QSoundSample(
            bank=data[offset],
            start=int.from_bytes(data[offset + 1 : offset + 3], "little"),
            loop=int.from_bytes(data[offset + 3 : offset + 5], "little"),
            end=int.from_bytes(data[offset + 5 : offset + 7], "little"),
            unity_key=data[offset + 7],
        )
        for offset in range(sample_start, sample_end, 8)
    ]


def load_instrument_sample_indices(
    data: bytes, metadata: GameMetadata
) -> dict[tuple[int, int], int]:
    if metadata.instrument_table_offset is None or metadata.instrument_banks is None:
        raise ValueError("instrument sample mapping requires instrument-table and instrument-banks XML attributes")

    instrument_start = metadata.instrument_table_offset
    indices: dict[tuple[int, int], int] = {}
    if metadata.instrument_table_format == "linear":
        instrument_end = instrument_start + metadata.instrument_banks * 256 * 8
        if instrument_end > len(data):
            raise ValueError("instrument table extends past the code ROM image")
        for bank in range(metadata.instrument_banks * 2):
            bank_offset = (bank // 2) * 256 + (bank % 2) * 128
            for program in range(128):
                row = bank_offset + program
                offset = instrument_start + row * 8
                indices[(bank, program)] = int.from_bytes(data[offset : offset + 2], "little")
        return indices

    pointer_end = instrument_start + metadata.instrument_banks * 2
    if pointer_end > len(data):
        raise ValueError("instrument table pointer list extends past the code ROM image")
    pointers = [
        int.from_bytes(data[offset : offset + 2], "little")
        for offset in range(instrument_start, pointer_end, 2)
    ]
    for bank_index, table_start in enumerate(pointers):
        if not table_start:
            continue
        if bank_index + 1 < len(pointers) and pointers[bank_index + 1] > table_start:
            table_end = pointers[bank_index + 1]
        else:
            table_end = table_start + 4 * 256
        if table_end > len(data) or table_start > table_end:
            raise ValueError(f"instrument table bank {bank_index} extends past the code ROM image")
        row_count = (table_end - table_start) // 4
        for row in range(min(row_count, 256)):
            offset = table_start + row * 4
            sample_index = int.from_bytes(data[offset : offset + 2], "little")
            if bank_index != 0 and sample_index == 0 and data[offset + 2] == 0:
                break
            bank = bank_index * 2 + row // 128
            program = row % 128
            indices[(bank, program)] = sample_index
    return indices


def load_sample_unity_keys(data: bytes, metadata: GameMetadata) -> dict[tuple[int, int], int]:
    samples = load_qsound_samples(data, metadata)
    instrument_samples = load_instrument_sample_indices(data, metadata)
    return {
        key: samples[resolve_sample_index(sample_index, len(samples))].unity_key
        for key, sample_index in instrument_samples.items()
    }


def resolve_sample_index(sample_index: int, sample_count: int) -> int:
    # Match the QSound instrument parser's legacy bank flag and invalid-index fallback.
    if sample_index >= 0x8000:
        sample_index -= 0x8000
    return sample_index if sample_index < sample_count else 0


def write_qsound_wavs(
    code_rom: bytes,
    pcm_rom: bytes,
    metadata: GameMetadata,
    output_dir: Path,
) -> int:
    samples = load_qsound_samples(code_rom, metadata)
    instrument_samples = load_instrument_sample_indices(code_rom, metadata)
    resolved_indices = {
        key: resolve_sample_index(sample_index, len(samples))
        for key, sample_index in instrument_samples.items()
    }
    if not instrument_samples:
        raise ValueError(f"no instrument sample references found for {metadata.archive!r}")

    base_address = samples[0].bank << 16
    output_dir.mkdir(parents=True, exist_ok=True)
    
    instruments_dir = output_dir / "instruments"
    instruments_dir.mkdir(parents=True, exist_ok=True)
    sample_wav_paths: dict[tuple[int, int], tuple[str, str]] = {}
    
    for bank, program in sorted(instrument_samples):
        sample_index = resolved_indices[(bank, program)]
        sample = samples[sample_index]
        start = (sample.bank << 16) | sample.start
        end = (
            (sample.bank + 1) << 16
            if sample.end == 0
            else (sample.bank << 16) | sample.end
        )
        start -= base_address
        end -= base_address
        if end < start:
            end = start
        if start < 0 or end > len(pcm_rom):
            raise ValueError(
                f"sample {sample_index} range 0x{start:x}-0x{end:x} "
                f"exceeds PCM ROM size 0x{len(pcm_rom):x}"
            )
        pcm = memoryview(pcm_rom)[start:end]
        # C4を基準に、unity_keyとの差を半音単位で再生周波数に反映
        original_frequency = QSOUND_SAMPLE_RATE
        C4_MIDI_NOTE = 60
        target_frequency = round(
            original_frequency * 2 ** ((C4_MIDI_NOTE - sample.unity_key) / 12)
        )
        filename = f"{bank}_{program}.wav"
        original_path = output_dir / filename
        adjusted_path = instruments_dir / filename
        sample_wav_paths[(bank, program)] = (
            original_path.relative_to(output_dir).as_posix(),
            adjusted_path.relative_to(output_dir).as_posix(),
        )

        for path, frequency in (
            (original_path, original_frequency),
            (adjusted_path, target_frequency),
        ):
            with wave.open(str(path), "wb") as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(frequency)
                chunk_size = 32768
                for offset in range(0, len(pcm), chunk_size):
                    chunk = pcm[offset : offset + chunk_size]
                    frames = bytearray(len(chunk) * 2)
                    # QSound's signed 8-bit values occupy the high byte of a 16-bit sample.
                    frames[1::2] = chunk
                    wav_file.writeframesraw(frames)

    manifest_path = output_dir / "instruments.csv"
    with manifest_path.open("w", encoding="utf-8", newline="") as manifest_file:
        writer = csv.writer(manifest_file)
        writer.writerow(
            ("bank", "program", "source_sample_index", "sample", "unity_key", "wav_original_rate", "wav")
        )
        for (bank, program), source_index in sorted(instrument_samples.items()):
            sample_index = resolved_indices[(bank, program)]
            original_wav, adjusted_wav = sample_wav_paths[(bank, program)]
            writer.writerow(
                (
                    bank,
                    program,
                    source_index,
                    sample_index,
                    samples[sample_index].unity_key,
                    original_wav,
                    adjusted_wav,
                )
            )
    return len(instrument_samples) * 2


def read_u16(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise ValueError(f"16-bit read outside ROM at 0x{offset:x}")
    return struct.unpack_from(">H", data, offset)[0]


def read_u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise ValueError(f"32-bit read outside ROM at 0x{offset:x}")
    return struct.unpack_from(">I", data, offset)[0]


def signed_byte(value: int) -> int:
    return value - 256 if value >= 128 else value


def midi_pitch_wheel(semitones: float) -> int:
    """Map pitch offset to MIDI's wheel using a +/-18-semitone range."""
    return max(0, min(16383, round(8192 + semitones * (8192 / 18))))


def pan_volume_multiplier(pan: int, edge_volume: float) -> float:
    if pan <= 64:
        edge_distance = (64 - pan) / 64
    else:
        edge_distance = min(1.0, (pan - 64) / 62)
    return 1.0 - (1.0 - edge_volume) * edge_distance


def decode_track(
    data: bytes,
    start: int,
    channel: int,
    name: str,
    sample_unity_keys: dict[tuple[int, int], int] | None = None,
    unity_key_reference: int | None = None,
    bank_lsb_offset: int = 2,
    expression_boost_percent: int = 0,
    program_transposes: dict[tuple[int, int], int] | None = None,
    program_modulation_enabled: dict[tuple[int, int], bool] | None = None,
    program_modulation_advance_ms: dict[tuple[int, int], int] | None = None,
    pan_edge_volume: float = 0.8,
    global_transpose_timeline: tuple[tuple[int, int], ...] | None = None,
    global_modulation_enabled: bool | None = None,
    global_modulation_advance_ms: int | None = None,
    program_pitch_bend_advance_ms: dict[tuple[int, int], int] | None = None,
    global_pitch_bend_advance_ms: int | None = None,
    monomode_ties: bool = False,
    fixed_expression: bool = False,
    all_sound_off: bool = False,
    stop_tick: int | None = None,
    volume_gamma: float = 0.6,
    program_dtracks: dict[tuple[int, int], DTrackMapping] | None = None,
) -> tuple[Track, list[tuple[int, int]]]:
    if not 0.0 <= pan_edge_volume <= 1.0:
        raise ValueError("pan edge volume must be between 0.0 and 1.0")
    if not math.isfinite(volume_gamma) or volume_gamma <= 0.0:
        raise ValueError("volume gamma must be a positive finite number")
    track = Track(name=name, channel=channel)
    tempo_events: list[tuple[int, int]] = []
    pos = start
    tick = 0
    note_state = 0
    note_duration = 0xFF
    transpose = 0
    global_transpose = 0
    global_transpose_index = 0
    shared_global_transpose = 0
    instrument_transpose = 0
    program_transpose = 0
    dtrack: DTrackMapping | None = None
    pitch_vibrato_enabled = False
    pitch_vibrato_interval_frames: int | None = None
    vibrato_frames_since_emit = 0
    pitch_bend_interval_frames: int | None = None
    pitch_bend_frames_since_emit = 0
    pitch_bend = 0
    portamento_rate = 0
    portamento_offset = 0.0
    portamento_target = 0.0
    midi_wheel = 8192
    midi_base_wheel = 8192
    midi_note_key: int | None = None
    tempo_ticks_per_iteration = 393
    frame_accumulator = 0.0
    vibrato_depth = 0
    lfo_rate = DEFAULT_LFO_RATE_INDEX
    lfo_phase = 0.0
    pending_vibrato_off_tick: int | None = None
    track_volume = 127
    expression_volume = 127
    pan = 64
    loops = [0] * 4
    loop_offsets = [0] * 4
    forever_offsets: set[int] = set()
    tied_key: int | None = None

    def active_global_transpose(at: int) -> int:
        nonlocal global_transpose_index, shared_global_transpose
        if global_transpose_timeline is None:
            return global_transpose
        while (
            global_transpose_index < len(global_transpose_timeline)
            and global_transpose_timeline[global_transpose_index][0] <= at
        ):
            shared_global_transpose = global_transpose_timeline[global_transpose_index][1]
            global_transpose_index += 1
        return shared_global_transpose

    track.add(0, 0, bytes((0xB0 | channel, 7, 127)))
    if fixed_expression:
        track.add(0, 0, bytes((0xB0 | channel, 11, 127)))
    else:
        initial_expression = round(127 * (100 + expression_boost_percent) / 100)
        initial_expression = round(
            initial_expression * pan_volume_multiplier(pan, pan_edge_volume)
        )
        track.add(0, 0, bytes((0xB0 | channel, 11, max(0, min(127, initial_expression)))))

    def modulation_depth() -> int:
        if vibrato_depth <= 42:
            return MODULATION_DEPTH_VALUES[0]
        if vibrato_depth <= 84:
            return MODULATION_DEPTH_VALUES[1]
        return MODULATION_DEPTH_VALUES[2]

    def emit_modulation(at: int) -> None:
        if pitch_vibrato_enabled:
            emit_pitch(at)
        else:
            value = 0 if vibrato_depth == 0 else modulation_depth()
            track.add(at, 1, bytes((0xB0 | channel, 1, value)))

    def emit_expression(at: int) -> None:
        if fixed_expression or dtrack is not None:
            return
        base_expression = round(track_volume * expression_volume / 127)
        combined = round(base_expression * (100 + expression_boost_percent) / 100)
        combined = round(combined * pan_volume_multiplier(pan, pan_edge_volume))
        combined = max(0, min(127, combined))
        combined = round(127 * (combined / 127) ** volume_gamma)
        track.add(at, 0, bytes((0xB0 | channel, 11, combined)))

    def fixed_velocity() -> int:
        base_expression = round(track_volume * expression_volume / 127)
        combined = round(base_expression * (100 + expression_boost_percent) / 100)
        combined = round(combined * pan_volume_multiplier(pan, pan_edge_volume))
        combined = max(0, min(127, combined))
        return round(127 * (combined / 127) ** volume_gamma)

    def note_velocity() -> int:
        if fixed_expression or dtrack is not None:
            return fixed_velocity()
        return NOTE_VELOCITY

    def emit_pitch(at: int, frame_update: bool = False) -> None:
        nonlocal midi_wheel, midi_base_wheel, vibrato_frames_since_emit
        nonlocal pitch_bend_frames_since_emit
        vibrato_offset = 0.0
        vibrato_active = pitch_vibrato_enabled and vibrato_depth and lfo_rate
        if vibrato_active:
            phase = lfo_phase % (4 * 65536)
            if phase < 65536:
                waveform = phase / 65536
            elif phase < 3 * 65536:
                waveform = 2 - phase / 65536
            else:
                waveform = phase / 65536 - 4
            vibrato_offset = waveform * VIBRATO_DEPTH_UNITS[vibrato_depth] / 256
        base_wheel = midi_pitch_wheel(pitch_bend / 256 + portamento_offset)
        wheel = midi_pitch_wheel(pitch_bend / 256 + portamento_offset + vibrato_offset)
        if frame_update and vibrato_active and pitch_vibrato_interval_frames is not None:
            vibrato_frames_since_emit += 1
            interval_reached = vibrato_frames_since_emit >= pitch_vibrato_interval_frames
            base_changed = base_wheel != midi_base_wheel
            if not interval_reached and not base_changed:
                return
            vibrato_frames_since_emit = 0
        elif frame_update and pitch_bend_interval_frames is not None:
            pitch_bend_frames_since_emit += 1
            interval_reached = pitch_bend_frames_since_emit >= pitch_bend_interval_frames
            if not interval_reached:
                return
            pitch_bend_frames_since_emit = 0
        else:
            vibrato_frames_since_emit = 0
            pitch_bend_frames_since_emit = 0
        midi_base_wheel = base_wheel
        if wheel != midi_wheel:
            track.add(at, 1, bytes((0xE0 | channel, wheel & 0x7F, (wheel >> 7) & 0x7F)))
            midi_wheel = wheel

    def select_program_modulation(bank: int, program: int, at: int) -> None:
        nonlocal pitch_vibrato_enabled, pitch_vibrato_interval_frames
        nonlocal vibrato_frames_since_emit, pitch_bend_interval_frames
        nonlocal pitch_bend_frames_since_emit
        use_pitch_vibrato = not (program_modulation_enabled or {}).get(
            (bank, program),
            global_modulation_enabled if global_modulation_enabled is not None else True,
        )
        advance_ms = (program_modulation_advance_ms or {}).get(
            (bank, program),
            global_modulation_advance_ms,
        )
        pitch_bend_advance_ms = (program_pitch_bend_advance_ms or {}).get(
            (bank, program),
            global_pitch_bend_advance_ms,
        )
        pitch_vibrato_interval_frames = (
            max(1, math.ceil(advance_ms * MUSIC_FRAME_RATE_HZ / 1000))
            if use_pitch_vibrato and advance_ms is not None
            else None
        )
        pitch_bend_interval_frames = (
            max(1, math.ceil(
                pitch_bend_advance_ms * MUSIC_FRAME_RATE_HZ / 1000
            ))
            if pitch_bend_advance_ms is not None
            else None
        )
        vibrato_frames_since_emit = 0
        pitch_bend_frames_since_emit = 0
        if use_pitch_vibrato == pitch_vibrato_enabled:
            return
        pitch_vibrato_enabled = use_pitch_vibrato
        if pitch_vibrato_enabled:
            track.add(at, 1, bytes((0xB0 | channel, 1, 0)))
            emit_pitch(at)
        else:
            emit_pitch(at)
            emit_modulation(at)

    def select_program(bank: int, program: int, at: int) -> None:
        nonlocal instrument_transpose, program_transpose, dtrack
        was_dtrack = dtrack is not None
        program_transpose = (program_transposes or {}).get((bank, program), 0)
        dtrack = (program_dtracks or {}).get((bank, program))
        if sample_unity_keys is not None:
            unity_key = sample_unity_keys.get((bank, program))
            instrument_transpose = (
                unity_key_reference - unity_key
                if unity_key is not None and unity_key_reference is not None
                else 0
            )
        if dtrack is None:
            bank_msb = 124
            bank_lsb = max(0, min(127, bank + bank_lsb_offset))
            output_program = program
            if was_dtrack:
                emit_expression(at)
        else:
            bank_msb = 125
            bank_lsb = 0
            output_program = dtrack.target_program
            track.add(at, 0, bytes((0xB0 | channel, 7, 127)))
            track.add(at, 0, bytes((0xB0 | channel, 11, 127)))
        track.add(at, 1, bytes((0xB0 | channel, 0, bank_msb)))
        track.add(at, 1, bytes((0xB0 | channel, 32, bank_lsb)))
        if all_sound_off:
            track.add(at, 1, bytes((0xB0 | channel, 120, 0)))
        track.add(at, 2, bytes((0xC0 | channel, output_program)))
        select_program_modulation(bank, program, at)

    def note_on(at: int, key: int, glide_from_key: int | None = None) -> None:
        nonlocal midi_note_key, portamento_offset, portamento_target
        if 0 <= key <= 127:
            midi_note_key = key
            portamento_offset = float(glide_from_key - key) if glide_from_key is not None else 0.0
            portamento_target = 0.0
            emit_pitch(at)
            velocity = note_velocity()
            track.add(at, 2, bytes((0x90 | channel, key, velocity)))
            track.note_count += 1

    def tie_pitch(at: int, key: int) -> None:
        nonlocal midi_note_key, portamento_offset, portamento_target
        if midi_note_key is None:
            note_on(at, key)
            return
        if monomode_ties:
            if key == midi_note_key or not 0 <= key <= 127:
                return
            track.add(at, 0, bytes((0x80 | channel, midi_note_key, 0)))
            velocity = note_velocity()
            track.add(at, 2, bytes((0x90 | channel, key, velocity)))
            midi_note_key = key
            portamento_offset = 0.0
            portamento_target = 0.0
            track.note_count += 1
            return
        portamento_target = float(key - midi_note_key)
        if portamento_rate == 0:
            portamento_offset = portamento_target
        emit_pitch(at)

    def note_off(at: int, key: int, priority: int = 0) -> None:
        nonlocal vibrato_depth, pending_vibrato_off_tick
        if 0 <= key <= 127:
            if pitch_vibrato_enabled and vibrato_depth and at > tick:
                pending_vibrato_off_tick = at
            else:
                vibrato_depth = 0
                pending_vibrato_off_tick = None
                emit_modulation(at)
            track.add(at, priority, bytes((0x80 | channel, key, 0)))

    def advance_time(delta: int) -> None:
        nonlocal frame_accumulator, portamento_offset, lfo_phase
        nonlocal vibrato_depth, pending_vibrato_off_tick
        if delta <= 0:
            return
        # 256 internal timing units elapse per MIDI tick at the current tempo.
        frames_per_tick = 256 / tempo_ticks_per_iteration
        elapsed_frames = frame_accumulator + delta * frames_per_tick
        frame_count = int(elapsed_frames)
        portamento_step = portamento_rate * 0.008

        for frame in range(frame_count):
            frame_tick = tick + (1 - frame_accumulator + frame) / frames_per_tick
            lfo_phase = (lfo_phase + LFO_RATE_UNITS[lfo_rate]) % (4 * 65536)
            distance = portamento_target - portamento_offset
            if distance:
                change = min(abs(distance), portamento_step)
                portamento_offset += change if distance > 0 else -change
            if pending_vibrato_off_tick is not None and frame_tick >= pending_vibrato_off_tick:
                vibrato_depth = 0
                reset_tick = pending_vibrato_off_tick
                pending_vibrato_off_tick = None
                emit_modulation(reset_tick)
            emit_pitch(round(frame_tick), frame_update=True)

        interval_end = tick + delta
        if pending_vibrato_off_tick is not None and pending_vibrato_off_tick <= interval_end:
            vibrato_depth = 0
            reset_tick = pending_vibrato_off_tick
            pending_vibrato_off_tick = None
            emit_modulation(reset_tick)
        frame_accumulator = elapsed_frames - frame_count

    for _ in range(MAX_STEPS):
        if stop_tick is not None and tick >= stop_tick:
            break
        if pos >= len(data):
            raise ValueError(f"track at 0x{start:x} ran past end of ROM")
        command_offset = pos
        status = data[pos]
        pos += 1

        if status >= 0x20:
            delta_index = ((status >> 5) & 7) - 1
            if note_state & 0x30 == 0:
                table = 1
            elif note_state & 0x10 == 0:
                table = 0
            else:
                note_state &= ~0x10
                table = 2
            if not 0 <= delta_index < 7:
                raise ValueError(f"invalid note duration selector at 0x{command_offset:x}")
            delta = DELTA_TABLE[table][delta_index]
            if status & 0x1F:
                key = (status & 0x1F) + OCTAVE_TABLE[note_state & 0x0F] - 1
                key += (
                    transpose
                    + active_global_transpose(tick)
                    + instrument_transpose
                    + program_transpose
                )
                if dtrack is not None:
                    key = dtrack.note
                duration = (delta * note_duration) >> 8
                is_tied = bool(note_state & 0x40)
                if is_tied:
                    if tied_key is None:
                        note_on(tick, key)
                    elif key != tied_key:
                        tie_pitch(tick, key)
                    tied_key = key
                else:
                    if tied_key is not None:
                        tie_pitch(tick, key)
                        if midi_note_key is not None:
                            note_off(tick + duration, midi_note_key)
                        tied_key = None
                    else:
                        note_on(tick, key)
                        note_off(tick + duration, key, 3 if duration == 0 else 0)
            advance_time(delta)
            tick += delta
            continue

        if status == 0x00:
            note_state ^= 0x20
        elif status == 0x01:
            note_state ^= 0x40
        elif status == 0x02:
            note_state |= 0x10
        elif status == 0x03:
            note_state ^= 8
        elif status == 0x04:
            note_state = (note_state & 0x97) | data[pos]
            pos += 1
        elif status == 0x05:
            tempo = read_u16(data, pos)
            pos += 2
            if tempo:
                tempo_ticks_per_iteration = tempo
                micros_per_quarter = round(
                    ((PPQN << 8) / tempo) / MUSIC_FRAME_RATE_HZ * 1_000_000
                )
                tempo_events.append((tick, micros_per_quarter))
        elif status in (0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D):
            value = data[pos]
            pos += 1
            if status == 0x06:
                note_duration = value
            elif status == 0x07:
                track_volume = round(127 * VOLUME_TABLE[value] / 0x1FFF)
                emit_expression(tick)
            elif status == 0x08:
                bank, program = value >> 7, value & 0x7F
                select_program(bank, program, tick)
            elif status == 0x09:
                note_state = (note_state & 0xF8) | value
            elif status == 0x0A:
                global_transpose = signed_byte(value)
                track.global_transpose_events.append((tick, global_transpose))
            elif status == 0x0B:
                transpose = signed_byte(value)
            elif status == 0x0C:
                pitch_bend = signed_byte(value)
                emit_pitch(tick)
            elif status == 0x0D:
                portamento_rate = value
        elif 0x0E <= status <= 0x11:
            loop_num = status - 0x0E
            if loops[loop_num] == 0 and loop_offsets[loop_num] == 0:
                loop_offsets[loop_num] = pos
                loops[loop_num] = data[pos]
                pos += 1
            elif loop_offsets[loop_num] != pos:
                raise ValueError(f"loop desynchronized in track at 0x{start:x}")
            else:
                loops[loop_num] -= 1
                pos += 1
            if data[pos] & 0x80:
                jump = pos + 2 + struct.unpack_from(">h", data, pos)[0]
                pos += 2
            else:
                jump_byte = data[pos]
                pos += 1
                jump = pos - jump_byte
            if loops[loop_num] == 0:
                loop_offsets[loop_num] = 0
            else:
                pos = jump
        elif 0x12 <= status <= 0x15:
            loop_num = status - 0x12
            if loops[loop_num] - 1 == 0:
                loops[loop_num] = 0
                loop_offsets[loop_num] = 0
                note_state = (note_state & 0x97) | data[pos]
                pos += 1
                jump = read_u16(data, pos)
                pos += 2
                pos += jump if jump < 0x8000 else jump - 0x10000
            else:
                pos += 3
        elif status == 0x16:
            if pos + 2 > len(data):
                break
            track.has_forever_loop = True
            if stop_tick is None:
                if command_offset in forever_offsets:
                    break
                forever_offsets.add(command_offset)
            jump = pos + 2 + struct.unpack_from(">h", data, pos)[0]
            pos = jump
        elif status == 0x17:
            break
        elif status == 0x18:
            pan = min(127, data[pos] * 4)
            if pan:
                pan -= 1
            track.add(tick, 1, bytes((0xB0 | channel, 10, pan)))
            emit_expression(tick)
            pos += 1
        elif status in (0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x20, 0x21, 0x22, 0x23):
            if pos >= len(data):
                raise ValueError(f"missing command operand at 0x{command_offset:x}")
            value = data[pos]
            pos += 1
            if status == 0x1B:
                if value >= len(VIBRATO_DEPTH_UNITS):
                    raise ValueError(f"unknown vibrato depth index {value} at 0x{command_offset:x}")
                vibrato_depth = value
                emit_modulation(tick)
            elif status == 0x1A:
                if value >= len(LFO_RATE_UNITS):
                    raise ValueError(f"unknown LFO rate index {value} at 0x{command_offset:x}")
                lfo_rate = value
            elif status == 0x1C:
                expression_volume = max(0, min(127, 127 - value))
                emit_expression(tick)
            elif status == 0x1D:
                pass
            elif status == 0x1E:
                vibrato_depth = 0
                pending_vibrato_off_tick = None
                emit_modulation(tick)
            elif status == 0x1F:
                bank, program = 2 + (value >> 7), value & 0x7F
                select_program(bank, program, tick)
        else:
            raise ValueError(f"unknown command 0x{status:02x} at 0x{command_offset:x}")
    else:
        raise ValueError(f"track at 0x{start:x} exceeded {MAX_STEPS} commands")

    if vibrato_depth != 0:
        vibrato_depth = 0
        pending_vibrato_off_tick = None
        emit_modulation(tick)
    if tied_key is not None and midi_note_key is not None:
        note_off(tick, midi_note_key)
    if any(event[2][0] & 0xF0 == 0xE0 for event in track.events):
        # The largest tied-note interval is one octave; extra range accommodates bend plus vibrato.
        for controller, value in ((101, 0), (100, 0), (6, 18), (38, 0), (101, 127), (100, 127)):
            track.add(0, -1, bytes((0xB0 | channel, controller, value)))
    return track, tempo_events


def variable_length(value: int) -> bytes:
    if value < 0:
        raise ValueError("negative MIDI delta time")
    buffer = value & 0x7F
    result = bytearray()
    while value >> 7:
        value >>= 7
        buffer <<= 8
        buffer |= (value & 0x7F) | 0x80
    while True:
        result.append(buffer & 0xFF)
        if buffer & 0x80:
            buffer >>= 8
        else:
            return bytes(result)


def make_midi_track(events: list[tuple[int, int, bytes]], track_name: str) -> bytes:
    name = track_name.encode("ascii", "replace")
    ordered = [(0, -2, b"\xFF\x03" + variable_length(len(name)) + name), *events]
    ordered.sort(key=lambda event: (event[0], event[1]))

    # 同一tick・チャンネル・コントローラーのCC7/CC11は、並び順の最後だけを残す。
    last_same_tick_controller: dict[tuple[int, int, int], int] = {}
    for index, (tick, _priority, message) in enumerate(ordered):
        if (message[0] & 0xF0) == 0xB0 and message[1] in (7, 11):
            channel = message[0] & 0x0F
            last_same_tick_controller[(tick, channel, message[1])] = index
    
    # イベントの重複排除と圧縮
    compressed_events = []
    previous_tick = 0
    last_message = None
    last_volume_values: dict[int, int] = {}
    last_expression_values: dict[int, int] = {}
    last_modulation_values: dict[int, int] = {}
    
    for index, (tick, _priority, message) in enumerate(ordered):
        if (message[0] & 0xF0) == 0xB0 and message[1] in (7, 11):
            channel = message[0] & 0x0F
            if last_same_tick_controller[(tick, channel, message[1])] != index:
                continue

        # ピッチベンドイベントが連続して同じ値の場合、マージする
        if (message[0] & 0xF0) == 0xE0 and last_message is not None and (last_message[0] & 0xF0) == 0xE0:
            # 同じピッチベンド値ならイベントをマージ
            if message == last_message:
                # 同じ値なので、tickを加算して次のイベントを待つ
                continue
        
        # コントロールメッセージの重複排除
        if (
            (message[0] & 0xF0) == 0xB0
            and last_message is not None
            and message[0] == last_message[0]
        ):
            # 同じコントロールメッセージで、同じコントロール番号なら値を比較
            if message[1] == last_message[1]:
                # ボリューム変更の場合、同じ値ならイベントをマージ
                if message[1] == 7 and last_message[2] == message[2]:
                    continue
                # それ以外のコントロールメッセージは通常通り処理
        
        # チャンネルごとのボリューム変更イベントの間引き
        if (message[0] & 0xF0) == 0xB0 and message[1] == 7:
            channel = message[0] & 0x0F
            if last_volume_values.get(channel) == message[2]:
                continue
            last_volume_values[channel] = message[2]

        # チャンネルごとのExpression変更イベントの間引き
        if (message[0] & 0xF0) == 0xB0 and message[1] == 11:
            channel = message[0] & 0x0F
            if last_expression_values.get(channel) == message[2]:
                continue
            last_expression_values[channel] = message[2]

        if (message[0] & 0xF0) == 0xB0 and message[1] == 1:
            channel = message[0] & 0x0F
            if last_modulation_values.get(channel) == message[2]:
                continue
            last_modulation_values[channel] = message[2]
        
        compressed_events.append((tick, _priority, message))
        last_message = message
    
    payload = bytearray()
    previous_tick = 0
    
    for tick, _priority, message in compressed_events:
        payload.extend(variable_length(tick - previous_tick))
        payload.extend(message)
        previous_tick = tick
    
    payload.extend(b"\x00\xFF\x2F\x00")
    return b"MTrk" + struct.pack(">I", len(payload)) + payload


def seconds_to_tick(
    target_seconds: float,
    tempo_events: list[tuple[int, int]],
) -> int:
    tempo = 500_000
    elapsed_seconds = 0.0
    current_tick = 0
    for event_tick, event_tempo in sorted(tempo_events):
        if event_tick <= current_tick:
            tempo = event_tempo
            continue
        segment_seconds = (event_tick - current_tick) * tempo / (PPQN * 1_000_000)
        if elapsed_seconds + segment_seconds >= target_seconds:
            remaining = target_seconds - elapsed_seconds
            return current_tick + round(
                remaining * PPQN * 1_000_000 / tempo
            )
        elapsed_seconds += segment_seconds
        current_tick = event_tick
        tempo = event_tempo
    remaining_ticks = round(
        (target_seconds - elapsed_seconds) * PPQN * 1_000_000 / tempo
    )
    return current_tick + max(0, remaining_ticks)


def midi_file(
    tracks: list[Track],
    tempo_events: list[tuple[int, int]],
    title: str,
    target_seconds: float | None = None,
    monomode: bool = False,
) -> bytes:
    conductor_events: list[tuple[int, int, bytes]] = []
    conductor_events.append(
        (0, -1, b"\xFF\x01" + variable_length(len(title.encode("ascii", "replace"))) + title.encode("ascii", "replace"))
    )
    conductor_events.append((0, -2, b"\xF0\x07\x7F\x7F\x04\x01\x00\x7F\xF7"))
    target_tick: int | None = None
    if target_seconds is not None:
        target_tick = seconds_to_tick(target_seconds, tempo_events)
        fade_start_seconds = max(0.0, target_seconds - 5.0)
        fade_duration = target_seconds - fade_start_seconds
        last_volume: int | None = None
        for step in range(25):
            ratio = step / 24
            volume = int(round(127 * ((1.0 - ratio) ** 2)))
            if volume == last_volume:
                continue
            last_volume = volume
            event_seconds = fade_start_seconds + fade_duration * ratio
            fade_tick = seconds_to_tick(event_seconds, tempo_events)
            sysex = (
                b"\xF0\x07\x7F\x7F\x04\x01\x00"
                + bytes((volume, 0xF7))
            )
            conductor_events.append((fade_tick, -2, sysex))
    seen_tempos: set[tuple[int, int]] = set()
    for tick, tempo in sorted(tempo_events):
        if target_tick is not None and tick > target_tick:
            continue
        if (tick, tempo) in seen_tempos:
            continue
        seen_tempos.add((tick, tempo))
        payload = b"\xFF\x51\x03" + tempo.to_bytes(3, "big")
        conductor_events.append((tick, -1, payload))
    channel_mode_controller = 0x7E if monomode else 0x7F
    for channel in range(16):
        conductor_events.append((0, -1, bytes((0xB0 | channel, channel_mode_controller, 0x00))))
    if target_tick is not None:
        conductor_events.append((target_tick, 10, b"\xFF\x06\x00"))
    events = list(conductor_events)
    for track in tracks:
        events.extend(
            event
            for event in track.events
            if target_tick is None or event[0] <= target_tick
        )
    chunk = make_midi_track(events, title)
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQN)
    return header + chunk


def safe_filename(title: str) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")
    return value or "track"


def track_length(track: Track) -> int:
    return max((tick for tick, _priority, _payload in track.events), default=0)


def convert_game(
    xml_path: Path,
    output_dir: Path | None = None,
    unity_key_reference: int | None = None,
    bank_lsb_offset: int = 2,
    expression_boost_percent: int = 0,
    pan_edge_volume: float = 0.8,
    volume_gamma: float = 0.6,
) -> None:
    if unity_key_reference is not None and not 0 <= unity_key_reference <= 127:
        raise ValueError("unity key reference must be between 0 and 127")
    if expression_boost_percent < 0:
        raise ValueError("CC11 boost percentage must not be negative")
    if not 0.0 <= pan_edge_volume <= 1.0:
        raise ValueError("pan edge volume must be between 0.0 and 1.0")
    if not math.isfinite(volume_gamma) or volume_gamma <= 0.0:
        raise ValueError("volume gamma must be a positive finite number")
    metadata = read_game_metadata(xml_path)
    data = load_code_rom(metadata)
    wav_count = 0
    if metadata.pcm_roms:
        if (
            metadata.instrument_table_offset is not None
            and metadata.instrument_banks is not None
            and metadata.sample_table_offset is not None
            and metadata.sample_table_length is not None
        ):
            pcm_data = load_pcm_rom(metadata)
            wav_count = write_qsound_wavs(
                data,
                pcm_data,
                metadata,
                WAV_DIR / metadata.archive,
            )
            print(
                f"Generated {wav_count} QSound sample WAV files "
                f"and instrument map in {WAV_DIR / metadata.archive}"
            )
        else:
            print(
                f"Skipping QSound WAV extraction for {metadata.archive}: "
                "instrument/sample table metadata is incomplete"
            )
    sample_unity_keys = (
        load_sample_unity_keys(data, metadata) if unity_key_reference is not None else None
    )
    first_sequence = 0
    for offset in range(SEQUENCE_TABLE, SEQUENCE_TABLE + 0x4000, 4):
        first_sequence = read_u32(data, offset) & 0x0FFFFF
        if first_sequence:
            break
    if first_sequence <= SEQUENCE_TABLE:
        raise ValueError("could not determine the sequence table length")
    table_length = first_sequence - SEQUENCE_TABLE

    output_dir = output_dir or MIDI_DIR / metadata.archive
    output_dir.mkdir(parents=True, exist_ok=True)
    generated = 0
    total_notes = 0
    for code, title in metadata.titles.items():
        pointer_offset = SEQUENCE_TABLE + code * 4
        if pointer_offset + 4 > SEQUENCE_TABLE + table_length:
            raise ValueError(f"song code 0x{code:02x} is outside the sequence table")
        song_offset = read_u32(data, pointer_offset) & 0x0FFFFF
        if song_offset == 0:
            raise ValueError(f"song code 0x{code:02x} has no sequence")
        flags = data[song_offset]
        if flags & 0x80:
            raise ValueError(f"song code 0x{code:02x} has an invalid sequence header")

        track_specs: list[tuple[int, int]] = []
        for slot in range(16):
            relative_offset = read_u16(data, song_offset + 1 + slot * 2)
            if relative_offset == 0:
                continue
            track_specs.append((slot, song_offset + relative_offset))

        forever_loop_slots: set[int] = set()

        def decode_song_tracks(
            global_transpose_timeline: tuple[tuple[int, int], ...] | None = None,
            stop_tick: int | None = None,
        ) -> tuple[list[Track], list[tuple[int, int]]]:
            song_tracks: list[Track] = []
            song_tempo_events: list[tuple[int, int]] = []
            for slot, track_start in track_specs:
                rules = metadata.rules_for_track(code, slot)
                track, tempos = decode_track(
                    data,
                    track_start,
                    slot,
                    f"Track {slot + 1:02d}",
                    sample_unity_keys,
                    unity_key_reference,
                    bank_lsb_offset,
                    expression_boost_percent,
                    rules.transposes,
                    {key: value for key, value in rules.modulation.items() if key is not None},
                    {key: value for key, value in rules.modulation_advance.items() if key is not None},
                    pan_edge_volume,
                    global_transpose_timeline,
                    rules.modulation.get(None),
                    rules.modulation_advance.get(None),
                    {key: value for key, value in rules.pitch_bend_advance.items() if key is not None},
                    rules.pitch_bend_advance.get(None),
                    monomode_ties=code in metadata.monomode_titles,
                    fixed_expression=rules.fixed_expression is True,
                    all_sound_off=rules.all_sound_off is True,
                    stop_tick=(
                        stop_tick
                        if slot in forever_loop_slots
                        else None
                    ),
                    volume_gamma=volume_gamma,
                    program_dtracks=rules.dtracks,
                )
                song_tracks.append(track)
                song_tempo_events.extend(tempos)
            return song_tracks, song_tempo_events

        tracks, tempo_events = decode_song_tracks()
        forever_loop_slots = {
            track.channel for track in tracks if track.has_forever_loop
        }
        stop_tick = max((track_length(track) for track in tracks), default=0)
        target_seconds = metadata.title_times.get(code)
        if target_seconds is not None:
            stop_tick = seconds_to_tick(target_seconds, tempo_events)
        if stop_tick:
            tracks, tempo_events = decode_song_tracks(stop_tick=stop_tick)
        global_transpose_timeline = tuple(
            sorted(
                (
                    event
                    for track in tracks
                    for event in track.global_transpose_events
                ),
                key=lambda event: event[0],
            )
        )
        if global_transpose_timeline:
            tracks, tempo_events = decode_song_tracks(
                global_transpose_timeline,
                stop_tick,
            )

        filename = f"{code:02x}_{safe_filename(title)}.mid"
        (output_dir / filename).write_bytes(
            midi_file(
                tracks,
                tempo_events,
                title,
                target_seconds,
                monomode=code in metadata.monomode_titles,
            )
        )
        generated += 1
        total_notes += sum(track.note_count for track in tracks)
        print(f"{filename}: {len(tracks)} tracks, {sum(t.note_count for t in tracks)} notes")

    print(f"Generated {generated} MIDI files ({total_notes} note-ons) in {output_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_xml", type=Path, help="game metadata XML file")
    parser.add_argument("--output-dir", type=Path, help="output directory (default: cps2/midi/<archive>)")
    parser.add_argument(
        "--unity-key-reference",
        type=int,
        default=None,
        metavar="MIDI_NOTE",
        help="enable per-instrument unity-key transposition to this MIDI note",
    )
    parser.add_argument(
        "--bank-lsb-offset",
        type=int,
        default=2,
        metavar="MIDI_VALUE",
        help="add this signed value to the Bank LSB on program changes (clamped to 0-127)",
    )
    parser.add_argument(
        "--cc11-boost-percent",
        type=int,
        default=0,
        metavar="PERCENT",
        help="increase CC11 Expression by this percentage",
    )
    parser.add_argument(
        "--pan-edge-volume",
        type=float,
        default=0.8,
        metavar="MULTIPLIER",
        help="CC11 multiplier at hard left/right pan (default: 0.8; linearly interpolated from center)",
    )
    parser.add_argument(
        "--volume-gamma",
        type=float,
        default=0.6,
        metavar="GAMMA",
        help="gamma-correct CC11 Expression values (default: 0.6; must be positive and finite)",
    )
    arguments = parser.parse_args()
    convert_game(
        arguments.game_xml,
        arguments.output_dir,
        arguments.unity_key_reference,
        arguments.bank_lsb_offset,
        arguments.cc11_boost_percent,
        arguments.pan_edge_volume,
        arguments.volume_gamma,
    )

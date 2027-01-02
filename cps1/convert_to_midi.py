#!/usr/bin/env python3
"""Convert CPS-1 V4.25 music sequences described by a game XML file to MIDI."""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
import wave
import xml.etree.ElementTree as ET
import zipfile
import zlib
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal


BASE_DIR = Path(__file__).resolve().parent
ROM_DIR = BASE_DIR / "roms"
MIDI_DIR = BASE_DIR / "midi"
WAV_DIR = BASE_DIR / "wav"
PPQN = 48
NOTE_VELOCITY = 127
MAX_STEPS = 200_000
PCM_SAMPLE_RATE = 7576
PCM_NOTE_BASE = 24
CPS1_FM_INSTRUMENT_SIZE = 40
VM5_PROGRAM_COUNT = 127
# VM5 algorithm and the YM2151 register index (0=M1, 1=M2, 2=C1, 3=C2) placed
# in each VM5 operator, for each YM2151 algorithm. None marks a muted operator.
VM5_ALGORITHMS = (
    (4, (0, 2, 1, 3)),
    (6, (0, 2, 1, 3)),
    (4, (None, 2, 1, 3)),
    (4, (None, 0, 2, 3)),
    (5, (0, 2, 1, 3)),
    (5, (0, 1, 0, 2)),
    (0, (0, 1, None, None)),
    (2, (0, 2, 1, 3)),
)
# Carrier operator positions of each VM5 algorithm.
VM5_CARRIERS = {
    0: (1,),
    1: (0, 1),
    2: (0, 1, 2, 3),
    3: (3,),
    4: (3,),
    5: (1, 3),
    6: (0, 3),
    7: (0, 2, 3),
}
FM_BANK_MSB = 124
FM_BANK_LSB = 2
FM_SPLIT_BANK_LSB = 3
PCM_BANK_MSB = 125
PCM_BANK_LSB = 0
PCM_MIDI_PROGRAM = 2
PCM_CHANNEL_VOLUME = 127
MIDI_MASTER_VOLUME = 100
VM5_KSL_SCALE = 0.5
FM_CHANNEL_DETUNE_SCALE = 1 / 16
MasterVolumeMode = Literal["v3v4_music", "v3v4_effect", "v5_music"]
DELTA_TABLE = (
    (2, 4, 8, 16, 32, 64, 128),
    (3, 6, 12, 24, 48, 96, 192),
    (0, 9, 18, 36, 72, 144, 0),
)
OCTAVE_TABLE = (0, 12, 24, 36, 48, 60, 72, 84, 24, 36, 48, 60, 72, 84, 96, 108)

TABLES_JSON = BASE_DIR / "tables.json"


def resolve_game_from_builtin(archive: str, code_roms: list[str]) -> tuple[int, str]:
    """Resolve (tables offset, format-version) from the built-in CPS-1 table.

    Match first on the XML's code ROM filename (most robust), then fall back
    to the MAME shortname (archive). The built-in table is sourced from
    VGMTrans mame_roms.json so the keys are MAME shortnames.
    """
    if not TABLES_JSON.is_file():
        raise ValueError(
            f"{TABLES_JSON.name} not found; create the built-in CPS-1 table"
        )
    data = json.loads(TABLES_JSON.read_text(encoding="utf-8"))
    games = data.get("games", {})

    # Primary: match by XML's code ROM filename (case-insensitive).
    rom_set = {r.lower() for r in code_roms}
    for entry in games.values():
        if any(rom.lower() in rom_set for rom in entry.get("audiocpu-roms", [])):
            return int(entry["tables"], 16), entry["format-version"]

    # Fallback: match by MAME shortname (archive).
    entry = games.get(archive)
    if entry is not None:
        return int(entry["tables"], 16), entry["format-version"]

    raise ValueError(
        f"archive {archive!r} not matched in {TABLES_JSON.name} by ROM name or "
        f"MAME shortname"
    )


@dataclass(frozen=True)
class Game:
    archive: str
    tables_offset: int
    version: str
    roms: tuple[tuple[int, str], ...]
    pcm_roms: tuple[tuple[int, str], ...]
    titles: dict[int, str]


@dataclass
class Track:
    name: str
    channel: int
    events: list[tuple[int, int, bytes]] = field(default_factory=list)
    note_count: int = 0
    bank_lsb: int = FM_BANK_LSB
    pitch_bend_semitones: int = 18
    pitch_bend_cents: int = 0

    def add(self, tick: int, priority: int, data: bytes) -> None:
        self.events.append((tick, priority, data))


def read_game(path: Path) -> Game:
    root = ET.parse(path).getroot()
    if root.tag != "game":
        raise ValueError(f"expected a <game> root in {path}")
    driver = root.find("driver")
    if driver is None or driver.get("type", "").lower() != "cps1":
        raise ValueError(f"{path} does not describe a CPS-1 game")
    romlist = root.find("romlist")
    if romlist is None:
        raise ValueError(f"missing <romlist> in {path}")
    archive = romlist.get("archive", "").strip()
    if not archive or Path(archive).name != archive or archive in (".", ".."):
        raise ValueError(f"invalid ROM archive name in {path}")
    # Collect code ROM names (needed for the built-in table lookup).
    code_rom_names = [
        (el.text or "").strip() for el in romlist.findall("rom")
        if el.get("type") == "code"
    ]
    if not code_rom_names:
        raise ValueError(f"no <rom type=\"code\"> entries in {path}")

    # The sound-program tables offset and the driver format are looked up
    # from the built-in table (cps1/tables.json, sourced from VGMTrans's
    # mame_roms.json) by matching on the code ROM filename or MAME shortname.
    tables_offset, version = resolve_game_from_builtin(
        archive, code_rom_names
    )
    if version not in (
        "CPS1_V1.00",
        "CPS1_V2.00",
        "CPS1_V3.50",
        "CPS1_V4.25",
        "CPS1_V5.00",
        "CPS1_V5.02",
    ):
        raise ValueError(
            f"unsupported CPS-1 format version {version!r} for {archive!r}; "
            f"expected CPS-1 format V1.00 through V5.02"
        )

    roms: list[tuple[int, str]] = []
    pcm_roms: list[tuple[int, str]] = []
    for element in romlist.findall("rom"):
        rom_type = element.get("type")
        if rom_type not in ("code", "pcm"):
            continue
        filename = (element.text or "").strip()
        try:
            offset = int(element.get("offset", ""), 0)
        except ValueError as error:
            raise ValueError(f"invalid code ROM offset for {filename!r}") from error
        if not filename or Path(filename).name != filename or offset < 0:
            raise ValueError(f"invalid code ROM entry in {path}")
        if rom_type == "code":
            roms.append((offset, filename))
        else:
            pcm_roms.append((offset, filename))
    if not roms:
        raise ValueError(f"no <rom type=\"code\"> entries in {path}")
    if not pcm_roms:
        raise ValueError(f"no <rom type=\"pcm\"> entries in {path}")

    titles_element = root.find("titlelist")
    if titles_element is None:
        raise ValueError(f"missing <titlelist> in {path}")
    titles: dict[int, str] = {}
    for element in titles_element.findall("title"):
        code_text = element.get("code", "")
        try:
            code = int(code_text, 0)
        except ValueError as error:
            raise ValueError(f"invalid song code {code_text!r} in {path}") from error
        title = (element.text or "").strip()
        if not 0 <= code <= 0xFF or not title:
            raise ValueError(f"invalid or empty song title for code {code_text!r}")
        # Duplicate codes (e.g. a demo loop reusing the same BGM) are allowed;
        # the last entry in the XML wins.
        titles[code] = title
    if not titles:
        raise ValueError(f"no <title> entries in {path}")
    return Game(archive, tables_offset, version, tuple(roms), tuple(pcm_roms), titles)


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


def read_u16(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise ValueError(f"16-bit read outside ROM at 0x{offset:x}")
    return struct.unpack_from(">H", data, offset)[0]


def read_u16_le(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise ValueError(f"16-bit read outside ROM at 0x{offset:x}")
    return struct.unpack_from("<H", data, offset)[0]


def signed_u16(value: int) -> int:
    return value - 0x10000 if value >= 0x8000 else value


def resolve_table_layout(data: bytes, tables_offset: int, version: str) -> tuple[int, int, int]:
    """Return (sequence_table_offset, num_sequences, instrument_table_offset)."""
    if version == "CPS1_V1.00":
        if tables_offset + 3 > len(data):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        num_sequences = data[tables_offset]
        sequence_table = tables_offset + 3
        instrument_table = sequence_table + (num_sequences + 1) * 2
        return sequence_table, num_sequences, instrument_table

    if version == "CPS1_V2.00":
        if tables_offset + 3 > len(data):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        num_sequences = data[tables_offset]
        sequence_table = tables_offset + 3
        instrument_table = read_u16(data, tables_offset + 1)
        return sequence_table, num_sequences, instrument_table

    if version == "CPS1_V3.50":
        if tables_offset + 4 > len(data):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        num_sequences = data[tables_offset]
        sequence_table = tables_offset + 4
        instrument_table = read_u16(data, tables_offset + 2)
        return sequence_table, num_sequences, instrument_table

    if version == "CPS1_V4.25":
        if tables_offset + 6 > len(data):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        num_sequences = data[tables_offset]
        sequence_table = tables_offset + 6
        instrument_table = read_u16(data, tables_offset + 2)
        return sequence_table, num_sequences, instrument_table

    if version in ("CPS1_V5.00", "CPS1_V5.02"):
        if tables_offset + 2 > len(data):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        instrument_table_length = read_u16(data, tables_offset)
        instrument_table = tables_offset + 2
        sequence_info = instrument_table + instrument_table_length
        if sequence_info >= len(data):
            raise ValueError(f"CPS-1 V5 sequence header outside ROM at 0x{sequence_info:x}")
        if version == "CPS1_V5.00":
            if sequence_info + 2 > len(data):
                raise ValueError(f"CPS-1 V5 sequence header outside ROM at 0x{sequence_info:x}")
            num_sequences = data[sequence_info]
            sequence_table = sequence_info + 2
        else:
            if sequence_info + 4 > len(data):
                raise ValueError(f"CPS-1 V5.02 sequence header outside ROM at 0x{sequence_info:x}")
            num_sequences = read_u16(data, sequence_info)
            sequence_table = sequence_info + 4
        return sequence_table, num_sequences, instrument_table

    raise ValueError(f"unsupported CPS-1 format version {version!r}")


def load_rom(game: Game) -> bytes:
    chunks: list[tuple[int, bytes, str]] = []
    for offset, filename in sorted(game.roms):
        chunks.append((offset, read_rom_file(game.archive, filename), filename))
    end = 0
    for offset, chunk, filename in chunks:
        if offset < end:
            raise ValueError(f"code ROM overlaps another ROM at 0x{offset:x}: {filename}")
        end = offset + len(chunk)
    image = bytearray(b"\xff" * end)
    for offset, chunk, _filename in chunks:
        image[offset : offset + len(chunk)] = chunk
    return bytes(image)


def load_pcm_rom(game: Game) -> bytes:
    chunks: list[tuple[int, bytes, str]] = []
    for offset, filename in sorted(game.pcm_roms):
        chunks.append((offset, read_rom_file(game.archive, filename), filename))
    end = 0
    for offset, chunk, filename in chunks:
        if offset < end:
            raise ValueError(f"PCM ROM overlaps another ROM at 0x{offset:x}: {filename}")
        end = offset + len(chunk)
    image = bytearray(b"\xff" * end)
    for offset, chunk, _filename in chunks:
        image[offset : offset + len(chunk)] = chunk
    return bytes(image)


def decode_msm6295(data: bytes) -> bytes:
    step_table = (
        16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66,
        73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253,
        279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
        1060, 1166, 1282, 1411, 1552,
    )
    index_shift = (-1, -1, -1, -1, 2, 4, 6, 8)
    signal = 0
    step_index = 0
    output = bytearray()
    for packed in data:
        for nibble in (packed >> 4, packed & 0x0F):
            step = step_table[step_index]
            difference = (
                (step if nibble & 0x04 else 0)
                + (step // 2 if nibble & 0x02 else 0)
                + (step // 4 if nibble & 0x01 else 0)
                + step // 8
            )
            signal += -difference if nibble & 0x08 else difference
            signal = max(-2048, min(2047, signal))
            step_index = max(0, min(48, step_index + index_shift[nibble & 0x07]))
            output.extend(struct.pack("<h", signal << 4))
    return bytes(output)


def decode_pcm_samples(pcm_rom: bytes) -> dict[int, bytes]:
    """Decode all MSM6295 PCM samples from the PCM ROM."""
    samples: dict[int, bytes] = {}
    sample_table_end = min(0x400, len(pcm_rom))
    for offset in range(8, sample_table_end - 7, 8):
        record = pcm_rom[offset : offset + 8]
        if record == b"\xff" * 8:
            break
        sample_index = offset // 8 - 1
        start = int.from_bytes(record[:4], "big") >> 8
        end = int.from_bytes(record[3:7], "big") >> 8
        if start == 0 or end <= start:
            continue
        if end > len(pcm_rom):
            raise ValueError(f"PCM sample {sample_index} ends outside the ROM: 0x{end:x}")
        samples[sample_index] = decode_msm6295(pcm_rom[start:end])
    return samples


def write_pcm_wavs(
    samples: dict[int, bytes],
    output_dir: Path,
    sample_indices: set[int] | None = None,
) -> int:
    """Write decoded PCM samples as WAV files assigned MIDI notes by index."""
    if not samples:
        return 0
    notes_by_sample = {
        sample_index: PCM_NOTE_BASE + index
        for index, sample_index in enumerate(sorted(samples))
    }
    if max(notes_by_sample.values()) > 127:
        raise ValueError("too many PCM waveforms to assign each one a MIDI note")
    output_dir.mkdir(parents=True, exist_ok=True)
    selected = set(notes_by_sample) if sample_indices is None else sample_indices
    if sample_indices is not None:
        selected_notes = {
            notes_by_sample[sample_index]
            for sample_index in selected
            if sample_index in notes_by_sample
        }
        for old_wav in output_dir.glob("*.wav"):
            try:
                old_note = int(old_wav.stem)
            except ValueError:
                continue
            if old_note not in selected_notes:
                old_wav.unlink()
    written = 0
    for sample_index, pcm_data in samples.items():
        if sample_index not in selected:
            continue
        note = notes_by_sample[sample_index]
        with wave.open(str(output_dir / f"{note:03d}.wav"), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(PCM_SAMPLE_RATE)
            wav_file.writeframes(pcm_data)
        written += 1
    return written


def build_pcm_notes_by_program(
    code_rom: bytes, tables_offset: int, samples: dict[int, bytes], version: str
) -> dict[int, int]:
    """Map CPS-1 PCM instrument programs to MIDI notes using decoded samples."""
    notes_by_sample = {
        sample_index: PCM_NOTE_BASE + index
        for index, sample_index in enumerate(sorted(samples))
    }
    if version in (
        "CPS1_V1.00",
        "CPS1_V2.00",
        "CPS1_V3.50",
        "CPS1_V5.00",
        "CPS1_V5.02",
    ):
        # These formats have no V4.25 PCM instrument table: the mapping is
        # identity (program N selects sample N-1), per VGMTrans CPS1Instr.cpp.
        notes_by_program: dict[int, int] = {}
        for program in range(1, VM5_PROGRAM_COUNT + 1):
            sample_index = program - 1
            if sample_index in notes_by_sample:
                notes_by_program[program] = notes_by_sample[sample_index]
        return notes_by_program

    if tables_offset + 6 > len(code_rom):
        raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
    instrument_table = read_u16(code_rom, tables_offset + 4)
    instrument_end = min(instrument_table + 128 * 4, len(code_rom))
    if instrument_table >= len(code_rom):
        raise ValueError(f"MSM6295 instrument table outside ROM at 0x{instrument_table:x}")
    notes_by_sample = {
        sample_index: PCM_NOTE_BASE + index
        for index, sample_index in enumerate(sorted(samples))
    }
    notes_by_program: dict[int, int] = {}
    for program in range(min(128, (instrument_end - instrument_table) // 4)):
        offset = instrument_table + program * 4
        if not code_rom[offset] & 0x80:
            break
        sample_index = code_rom[offset + 1] - 1
        if sample_index in notes_by_sample:
            notes_by_program[program] = notes_by_sample[sample_index]
    return notes_by_program


def used_pcm_sample_indices(
    samples: dict[int, bytes],
    pcm_notes_by_program: dict[int, int],
    used_programs: set[int],
) -> set[int]:
    """Resolve actually-used PCM programs back to their ROM sample indices."""
    sample_by_note = {
        PCM_NOTE_BASE + index: sample_index
        for index, sample_index in enumerate(sorted(samples))
    }
    return {
        sample_by_note[note]
        for program in used_programs
        if (note := pcm_notes_by_program.get(program)) in sample_by_note
    }


def vm5_rate_from_ym_5bit(rate: int) -> int:
    """Scale a nonzero 5-bit YM2151 decay/sustain rate to MA's 4-bit range."""
    if not rate:
        return 0
    return max(1, min(15, round(rate * 15 / 31)))


def vm5_feedback(feedback: int) -> int:
    # ymfm shifts the sum of two 14-bit outputs by (10 - FB); MA feeds back
    # their normalized average times FB/24 cycles. Match peak phase depth.
    return min(7, (3 * (1 << feedback) + 4) // 8)


@dataclass(frozen=True)
class Cps1KeyScaling:
    key_codes: bytes
    key_curve: bytes
    multiply: bytes

    def attenuation(self, note: int, key_scale: int) -> int:
        # The driver's table starts with a duplicated zero before YM note C0.
        return self.attenuation_for_key_code(self.key_codes[note - 11], key_scale)

    def attenuation_for_key_code(self, key_code: int, key_scale: int) -> int:
        index = (key_code >> 1) & 0x3F
        if key_scale & 0x80:
            index += 0x40
        curve = self.key_curve[index]
        scale = key_scale & 0x0F
        value = self.multiply[(curve & 0xF0) | scale]
        value += self.multiply[((curve & 0x0F) << 4) | scale] >> 4
        return (value >> 3) & 0x1F

    def vm5_ksl(self, key_scale: int) -> int:
        # ma_fm_core approximates KSL as 0/1.5/3/6 dB per octave above C4.
        delta_db = 0.75 * VM5_KSL_SCALE * (
            self.attenuation(72, key_scale) - self.attenuation(60, key_scale)
        )
        return min(range(4), key=lambda ksl: abs((0, 1.5, 3, 6)[ksl] - delta_db))


def cps1_key_scaling(code_rom: bytes, version: str) -> Cps1KeyScaling | None:
    # These addresses are verified for the matching SF2CE/Knights driver code.
    if version != "CPS1_V4.25" or zlib.crc32(code_rom[0x890:0xC00]) != 0xA49B1973:
        return None
    return Cps1KeyScaling(
        code_rom[0xB86:0xBE8], code_rom[0x9F8:0xA78], code_rom[0xA86:0xB86]
    )


def convert_cps1_fm_instrument(
    instrument: bytes, program: int, split_layer: bool = False,
    key_scaling: Cps1KeyScaling | None = None,
    direct_tl: bool = False,
) -> bytes:
    if len(instrument) != CPS1_FM_INSTRUMENT_SIZE:
        raise ValueError(f"expected a {CPS1_FM_INSTRUMENT_SIZE}-byte CPS-1 FM instrument")

    algorithm = instrument[5] & 0x07
    feedback = vm5_feedback(instrument[5] >> 3 & 0x07)
    vm5_algorithm, source_operator_order = VM5_ALGORITHMS[algorithm]
    operator_order: tuple[int | None, ...] = source_operator_order
    if split_layer:
        split_routes = {
            2: (0, (0, 3, None, None)),
            3: (0, (1, 3, None, None)),
            5: (0, (0, 3, None, None)),
            6: (1, (2, 3, None, None)),
        }
        if algorithm not in split_routes:
            raise ValueError(f"YM2151 algorithm {algorithm} has no split VM5 layer")
        vm5_algorithm, operator_order = split_routes[algorithm]
    algorithm_matches = algorithm in (0, 4, 7)
    lfo_enabled = bool(instrument[1] & 0x80)
    lfo_rate = round(instrument[2] * 3 / 255) if lfo_enabled else 0
    pitch_depth = round((instrument[6] >> 4) * 3 / 15) if lfo_enabled else 0
    amplitude_depth = instrument[6] & 0x03 if lfo_enabled else 0

    suffix = "B" if split_layer else ("" if algorithm_matches else " *")
    name = f"@{program:03d}{suffix}".encode("ascii").ljust(16, b"\x00")
    result = bytearray(
        struct.pack(
            ">H16s6B",
            0,
            name,
            0,
            FM_BANK_MSB,
            FM_SPLIT_BANK_LSB if split_layer else FM_BANK_LSB,
            program,
            0,
            0,
        )
    )
    result.extend((0, 0x79, (lfo_rate << 6) | vm5_algorithm))

    for vm5_operator, operator in enumerate(operator_order):
        if operator is None:
            if algorithm == 3 and not split_layer and vm5_operator == 0:
                op2_source = operator_order[1]
                if op2_source is None:
                    raise ValueError("YM2151 algorithm 3 requires a VM5 OP2 source")
                ym_feedback = instrument[5] >> 3 & 0x07
                multiplier = instrument[20 + op2_source] & 0x0F
                result.extend(
                    (
                        0,
                        0,
                        0,
                        (63 - 2 * ym_feedback) << 2,
                        0,
                        multiplier << 4,
                        ym_feedback,
                    )
                )
                continue
            result.extend((0, 0, 0, 63 << 2, 0, 0, 0))
            continue
        dt_multiplier = instrument[20 + operator]
        key_attack = instrument[24 + operator]
        am_decay = instrument[28 + operator]
        dt2_sustain = instrument[32 + operator]
        sustain_release = instrument[36 + operator]

        total_level = cps1_operator_attenuation(instrument, operator, direct_tl)
        ksl = 0
        if key_scaling is not None:
            driver_key_scale = instrument[9 + operator * 3]
            total_level += key_scaling.attenuation(60, driver_key_scale)
            ksl = key_scaling.vm5_ksl(driver_key_scale)
        total_level = max(0, min(63, total_level))
        key_scale = key_attack >> 6
        # YM2151 KS 2-3 is closest to the MA-5 strong rate scaling (KSR).
        ksr = 1 if key_scale >= 2 else 0
        attack = vm5_rate_from_ym_5bit(key_attack & 0x1F)
        decay = vm5_rate_from_ym_5bit(am_decay & 0x1F)
        sustain_rate = vm5_rate_from_ym_5bit(dt2_sustain & 0x1F)
        release = max(1, sustain_release & 0x0F)
        sustain_level = sustain_release >> 4
        amplitude_enabled = lfo_enabled and bool(am_decay & 0x80)
        vibrato_enabled = lfo_enabled and pitch_depth > 0

        result.extend(
            (
                (sustain_rate << 4) | ksr,
                (release << 4) | decay,
                (attack << 4) | sustain_level,
                (total_level << 2) | ksl,
                (amplitude_depth << 5)
                | (0x10 if amplitude_enabled else 0)
                | (pitch_depth << 1)
                | (1 if vibrato_enabled else 0),
                ((dt_multiplier & 0x0F) << 4) | (dt_multiplier >> 4 & 0x07),
                feedback if operator == 0 else 0,  # follows YM2151 M1
            )
        )
    return bytes(result)


def cps1_operator_attenuation(
    instrument: bytes, operator: int, direct_tl: bool = False,
) -> int:
    volume_offset = 8 + operator * 3
    if direct_tl:
        return instrument[volume_offset] & 0x7F
    volume = instrument[volume_offset + 2]
    packed_volume = ((volume << 8) | (volume >> 4)) & 0x0F07
    key_attenuation = packed_volume >> 8
    scaled_volume = ((packed_volume & 0xFF) * 2) & 0x0F
    return (
        max(0, 16 + key_attenuation - (15 * scaled_volume // 16))
        + instrument[volume_offset]
    )


def load_cps1_instruments(code_rom: bytes, tables_offset: int, version: str) -> list[bytes]:
    if version == "CPS1_V1.00":
        _, _, instrument_table = resolve_table_layout(code_rom, tables_offset, version)
        record_size = CPS1_FM_INSTRUMENT_SIZE
    elif version == "CPS1_V2.00":
        # V2.00: 3-byte header ([count][FM table ptr (2B BE)]), 32-byte records.
        if tables_offset + 3 > len(code_rom):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        instrument_table = read_u16(code_rom, tables_offset + 1)
        record_size = 32
    elif version == "CPS1_V3.50":
        # V3.50: 4-byte header ([count][masterVol][FM table ptr (2B BE)]), 40-byte records.
        if tables_offset + 4 > len(code_rom):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        instrument_table = read_u16(code_rom, tables_offset + 2)
        record_size = CPS1_FM_INSTRUMENT_SIZE
    elif version == "CPS1_V4.25":
        if tables_offset + 6 > len(code_rom):
            raise ValueError(f"CPS-1 tables header outside ROM at 0x{tables_offset:x}")
        instrument_table = read_u16(code_rom, tables_offset + 2)
        record_size = CPS1_FM_INSTRUMENT_SIZE
    elif version in ("CPS1_V5.00", "CPS1_V5.02"):
        _, _, instrument_table = resolve_table_layout(code_rom, tables_offset, version)
        record_size = 32
    else:
        raise ValueError(f"unsupported CPS-1 format version {version!r}")
    table_end = instrument_table + VM5_PROGRAM_COUNT * record_size
    if table_end > len(code_rom):
        raise ValueError("CPS-1 YM2151 instrument table extends past the code ROM")
    instruments = [
        code_rom[
            instrument_table + program * record_size :
            instrument_table + (program + 1) * record_size
        ]
        for program in range(VM5_PROGRAM_COUNT)
    ]
    if version in ("CPS1_V2.00", "CPS1_V5.00", "CPS1_V5.02"):
        remapped: list[bytes] = []
        for instrument in instruments:
            out = bytearray(CPS1_FM_INSTRUMENT_SIZE)
            out[1] = instrument[1]
            out[2] = instrument[2]
            out[3] = instrument[3]
            out[4] = instrument[4]
            out[5] = instrument[7]
            out[6] = instrument[6]
            out[7] = instrument[0]
            volume_offset = 12 if version == "CPS1_V2.00" else 28
            parameter_offset = 16 if version == "CPS1_V2.00" else 12
            for operator in range(4):
                out[8 + operator * 3] = instrument[volume_offset + operator] & 0x7F
                out[20 + operator] = instrument[8 + operator]
                out[24 + operator] = instrument[parameter_offset + operator]
                out[28 + operator] = instrument[parameter_offset + 4 + operator]
                out[32 + operator] = instrument[parameter_offset + 8 + operator]
                out[36 + operator] = instrument[parameter_offset + 12 + operator]
            remapped.append(bytes(out))
        return remapped
    return instruments


def used_fm_programs(tracks: list[Track]) -> set[int]:
    programs: set[int] = set()
    for track in tracks:
        if track.channel == 9 or track.bank_lsb != FM_BANK_LSB:
            continue
        current_program = 0
        for _tick, _priority, payload in sorted(track.events, key=lambda event: (event[0], event[1])):
            status = payload[0] & 0xF0
            if status == 0xC0:
                current_program = payload[1]
            elif status == 0x90 and payload[2] != 0:
                programs.add(current_program)
    return programs


def merge_fm_tracks(tracks: list[Track]) -> list[Track]:
    result: list[Track] = []
    groups: list[tuple[Track, list[tuple[int, int, bytes]], set[int]]] = []
    allowed_controllers = {6, 7, 10, 11, 38, 100, 101}

    for track in tracks:
        if track.channel == 9 or not track.note_count:
            result.append(track)
            continue
        controls: list[tuple[int, int, bytes]] = []
        notes: set[int] = set()
        note_events: list[tuple[int, int, bytes]] = []
        for tick, priority, payload in sorted(track.events, key=lambda event: (event[0], event[1])):
            if not payload or payload[0] >= 0xF0 or payload[0] & 0x0F != track.channel:
                break
            kind = payload[0] & 0xF0
            if kind in (0x80, 0x90) and len(payload) == 3:
                notes.add(payload[1])
                note_events.append((tick, priority, payload))
            elif (
                (kind == 0xC0 and len(payload) == 2)
                or (kind == 0xE0 and len(payload) == 3)
                or (kind == 0xB0 and len(payload) == 3 and payload[1] in allowed_controllers)
            ):
                controls.append((tick, priority, bytes((kind,)) + payload[1:]))
            else:
                break
        else:
            if {(tick, priority) for tick, priority, _ in note_events} & {
                (tick, priority) for tick, priority, _ in controls
            }:
                result.append(track)
                continue
            for merged, merged_controls, merged_notes in groups:
                if (
                    track.channel != merged.channel
                    and track.bank_lsb == merged.bank_lsb
                    and controls == merged_controls
                    and notes.isdisjoint(merged_notes)
                ):
                    for tick, priority, payload in note_events:
                        merged.add(
                            tick, priority,
                            bytes(((payload[0] & 0xF0) | merged.channel,)) + payload[1:],
                        )
                    merged.note_count += track.note_count
                    merged_notes.update(notes)
                    break
            else:
                merged = replace(track, events=list(track.events))
                result.append(merged)
                groups.append((merged, controls, notes))
            continue
        result.append(track)
    return result


def duplicate_split_tracks(tracks: list[Track], split_programs: set[int]) -> list[Track]:
    if not split_programs:
        return tracks

    occupied_channels = {track.channel for track in tracks}
    available_channels = [
        channel for channel in range(16)
        if channel != 9 and channel not in occupied_channels
    ]
    result = list(tracks)

    for track in tracks:
        if track.channel == 9 or track.bank_lsb != FM_BANK_LSB:
            continue
        current_program = 0
        has_split_notes = False
        for _tick, _priority, payload in sorted(
            track.events, key=lambda event: (event[0], event[1])
        ):
            status = payload[0] & 0xF0
            if status == 0xC0:
                current_program = payload[1]
            elif status == 0x90 and len(payload) >= 3 and payload[2] != 0:
                has_split_notes |= current_program in split_programs
        if not has_split_notes:
            continue
        if not available_channels:
            raise ValueError("not enough free MIDI channels for split FM voices")
        channel = available_channels.pop(0)
        split_track = Track(
            f"{track.name} split",
            channel,
            bank_lsb=FM_SPLIT_BANK_LSB,
        )
        if 0 in split_programs:
            split_track.add(0, 0, bytes((0xC0 | channel, 0)))

        current_program = 0
        active_split_notes: dict[int, int] = {}

        for _tick, _priority, payload in sorted(
            track.events, key=lambda event: (event[0], event[1])
        ):
            status = payload[0] & 0xF0
            if status == 0xC0:
                current_program = payload[1]
                if current_program in split_programs:
                    split_track.add(
                        _tick, _priority,
                        bytes((0xC0 | split_track.channel, current_program)),
                    )
                continue
            if status == 0x90 and len(payload) >= 3 and payload[2] != 0:
                if current_program in split_programs:
                    split_track.add(
                        _tick, _priority,
                        bytes(((payload[0] & 0xF0) | split_track.channel,)) + payload[1:],
                    )
                    note = payload[1]
                    active_split_notes[note] = active_split_notes.get(note, 0) + 1
                    split_track.note_count += 1
                continue
            if status == 0x80 or (
                status == 0x90 and len(payload) >= 3 and payload[2] == 0
            ):
                note = payload[1]
                if active_split_notes.get(note, 0):
                    split_track.add(
                        _tick, _priority,
                        bytes(((payload[0] & 0xF0) | split_track.channel,)) + payload[1:],
                    )
                    active_split_notes[note] -= 1
                continue
            if payload[0] < 0xF0:
                split_track.add(
                    _tick, _priority,
                    bytes(((payload[0] & 0xF0) | split_track.channel,)) + payload[1:],
                )
        result.append(split_track)

    return result


def selected_instruments(
    code_rom: bytes, tables_offset: int, version: str, programs: set[int] | None
) -> list[tuple[int, bytes]]:
    instruments = load_cps1_instruments(code_rom, tables_offset, version)
    selected = set(range(len(instruments))) if programs is None else programs
    invalid = sorted(program for program in selected if not 0 <= program < len(instruments))
    if invalid:
        raise ValueError(f"YM2151 program numbers outside the instrument table: {invalid}")
    return [
        (program, instruments[program].ljust(CPS1_FM_INSTRUMENT_SIZE, b"\x00"))
        for program in sorted(selected)
    ]


def write_vm5_library(
    code_rom: bytes, tables_offset: int, output_path: Path, version: str,
    programs_used: set[int] | None = None,
    split_programs: set[int] | None = None,
) -> int:
    programs = bytearray()
    instruments = selected_instruments(code_rom, tables_offset, version, programs_used)
    key_scaling = cps1_key_scaling(code_rom, version)
    direct_tl = version in ("CPS1_V2.00", "CPS1_V5.00", "CPS1_V5.02")
    split_programs = set() if split_programs is None else split_programs
    if not split_programs <= {program for program, _instrument in instruments}:
        raise ValueError("split VM5 programs must also be selected base programs")
    if len(instruments) + len(split_programs) > 128:
        raise ValueError("VM5 library exceeds the 128 voice-record limit after split voices")
    for program, instrument in instruments:
        programs.extend(convert_cps1_fm_instrument(
            instrument, program, key_scaling=key_scaling, direct_tl=direct_tl
        ))
    for program, instrument in instruments:
        if program in split_programs:
            programs.extend(convert_cps1_fm_instrument(
                instrument, program, split_layer=True, key_scaling=key_scaling,
                direct_tl=direct_tl,
            ))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(b"VOM5" + struct.pack(">I", len(programs)) + programs)
    return len(instruments) + len(split_programs)


def convert_cps1_instrument_to_opm(
    instrument: bytes, program: int, archive: str,
    key_scaling: Cps1KeyScaling | None = None,
    direct_tl: bool = False,
) -> str:
    if len(instrument) != CPS1_FM_INSTRUMENT_SIZE:
        raise ValueError(f"expected a {CPS1_FM_INSTRUMENT_SIZE}-byte CPS-1 FM instrument")

    feedback = instrument[5] >> 3 & 0x07
    algorithm = instrument[5] & 0x07
    archive_name = re.sub(r"[^A-Za-z0-9_-]", "_", archive.upper())[:8] or "CPS1"
    lines = [
        f"@:{program} {archive_name} {program:03d}",
        "LFO: 0 0 0 0 0",
        f"CH: 64 {feedback} {algorithm} 0 0 120 0",
    ]
    for operator, name in enumerate(("M1", "M2", "C1", "C2")):
        dt_multiplier = instrument[20 + operator]
        key_attack = instrument[24 + operator]
        am_decay = instrument[28 + operator]
        dt2_sustain = instrument[32 + operator]
        sustain_release = instrument[36 + operator]
        total_level = cps1_operator_attenuation(instrument, operator, direct_tl)
        if key_scaling is not None:
            total_level += key_scaling.attenuation(60, instrument[9 + operator * 3])
        parameters = (
            key_attack & 0x1F,
            am_decay & 0x1F,
            dt2_sustain & 0x1F,
            sustain_release & 0x0F,
            sustain_release >> 4,
            min(127, total_level),
            key_attack >> 6 & 0x03,
            dt_multiplier & 0x0F,
            dt_multiplier >> 4 & 0x07,
            dt2_sustain >> 6 & 0x03,
            am_decay >> 7,
        )
        lines.append(f"{name}: " + " ".join(str(value) for value in parameters))
    return "\n".join(lines)


def write_opm_library(
    code_rom: bytes, tables_offset: int, archive: str, output_path: Path, version: str,
    programs_used: set[int] | None = None,
) -> int:
    instruments = selected_instruments(code_rom, tables_offset, version, programs_used)
    key_scaling = cps1_key_scaling(code_rom, version)
    direct_tl = version in ("CPS1_V2.00", "CPS1_V5.00", "CPS1_V5.02")
    entries = [
        convert_cps1_instrument_to_opm(instrument, program, archive, key_scaling, direct_tl)
        for program, instrument in instruments
    ]
    text = (
        "// YM2151 OPM instrument definitions exported from CPS-1 ROM data.\n"
        "// Operator register fields are mapped from the CPS-1 instrument records.\n"
        "// LFO, pan and AMS/PMS sensitivity are not decoded and use neutral defaults.\n\n"
        + "\n\n".join(entries)
        + "\n"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="ascii", newline="\r\n")
    return len(instruments)


def signed_byte(value: int) -> int:
    return value - 256 if value >= 128 else value


def variable_length(value: int) -> bytes:
    result = bytearray((value & 0x7F,))
    value >>= 7
    while value:
        result.insert(0, (value & 0x7F) | 0x80)
        value >>= 7
    return bytes(result)


def midi_track(events: list[tuple[int, int, bytes]]) -> bytes:
    output = bytearray()
    previous_tick = 0
    for tick, _priority, payload in sorted(events, key=lambda event: (event[0], event[1])):
        if tick < previous_tick:
            raise ValueError("MIDI events are not in chronological order")
        output.extend(variable_length(tick - previous_tick))
        output.extend(payload)
        previous_tick = tick
    output.extend(b"\x00\xff\x2f\x00")
    return b"MTrk" + struct.pack(">I", len(output)) + output


def make_midi(
    tracks: list[Track],
    tempo_events: list[tuple[int, int]],
    ppqn: int = PPQN,
) -> bytes:
    track_name = b"CPS-1"
    events: list[tuple[int, int, bytes]] = [
        (0, -3, b"\xf0" + variable_length(5) + b"\x7e\x7f\x09\x01\xf7"),
        (0, -2, b"\xf0" + variable_length(7)
         + bytes((0x7F, 0x7F, 0x04, 0x01, 0, MIDI_MASTER_VOLUME, 0xF7))),
        (0, 0, b"\xff\x03" + bytes((len(track_name),)) + track_name)
    ]
    channel_banks: dict[int, int] = {}
    for track in tracks:
        if track.channel == 9:
            continue
        previous_bank = channel_banks.setdefault(track.channel, track.bank_lsb)
        if previous_bank != track.bank_lsb:
            raise ValueError(f"MIDI channel {track.channel + 1} is assigned to multiple FM banks")

    def add_bank_select(tick: int, priority: int, channel: int, bank_lsb: int) -> None:
        msb, lsb = (PCM_BANK_MSB, PCM_BANK_LSB) if channel == 9 else (FM_BANK_MSB, bank_lsb)
        events.append((tick, priority, bytes((0xB0 | channel, 0, msb))))
        events.append((tick, priority, bytes((0xB0 | channel, 32, lsb))))

    fm_channels = sorted({track.channel for track in tracks if track.channel != 9})
    for channel in fm_channels:
        events.append((0, 0, bytes((0xB0 | channel, 127, 0))))
        add_bank_select(0, 0, channel, channel_banks[channel])
        events.append((0, 0, bytes((0xB0 | channel, 7, 127))))
        events.append((0, 0, bytes((0xB0 | channel, 11, 127))))
    if any(track.channel == 9 for track in tracks):
        events.append((0, 0, bytes((0xB9, 127, 0))))
        add_bank_select(0, 0, 9, PCM_BANK_LSB)
        events.append((0, 0, bytes((0xC9, PCM_MIDI_PROGRAM))))
        events.append((0, 0, bytes((0xB9, 7, PCM_CHANNEL_VOLUME))))
    for tick, micros_per_beat in sorted(set(tempo_events)):
        events.append((tick, 1, b"\xff\x51\x03" + micros_per_beat.to_bytes(3, "big")))
    for track in tracks:
        for tick, priority, payload in track.events:
            if payload[0] & 0xF0 == 0xC0:
                channel = payload[0] & 0x0F
                bank_lsb = PCM_BANK_LSB if channel == 9 else channel_banks[channel]
                add_bank_select(tick, priority, channel, bank_lsb)
            events.append((tick, priority, payload))
    chunk = midi_track(events)
    return b"MThd" + struct.pack(">IHHH", 6, 0, 1, ppqn) + chunk


def fm_volume_velocity(volume: int) -> int:
    if volume == 0:
        return 0
    # Approximate the MA-5 velocity curve as amplitude proportional to velocity squared.
    return max(1, round(127 * 10 ** (-0.75 * (127 - volume) / 40)))


def finish_pitch_bends(track: Track, bends: list[tuple[int, float]]) -> None:
    maximum = max((abs(value) for _, value in bends), default=0)
    if maximum > 18:
        semitones = math.ceil(maximum)
        if semitones <= 127:
            track.pitch_bend_semitones = semitones
        else:
            track.pitch_bend_semitones = 127
            track.pitch_bend_cents = min(99, math.ceil((maximum - 127) * 100))
    sensitivity = track.pitch_bend_semitones + track.pitch_bend_cents / 100
    for index, value in bends:
        tick, priority, _ = track.events[index]
        wheel = max(0, min(16383, round(8192 + value * 8192 / sensitivity)))
        track.events[index] = (
            tick, priority, bytes((0xE0 | track.channel, wheel & 0x7F, wheel >> 7))
        )


def move_fm_volume_to_velocity(
    track: Track,
    master_mode: MasterVolumeMode | None = None,
    game_master_volume: int = 127,
    master_timeline: Sequence[tuple[int, int, int]] = (),
) -> None:
    events = sorted(track.events, key=lambda event: (event[0], event[1]))
    volume_indices = [
        i for i, (_, _, payload) in enumerate(events)
        if payload[:2] == bytes((0xB0 | track.channel, 7))
    ]
    ends: dict[int, int] = {}
    active: dict[int, int] = {}
    for i, (_, _, payload) in enumerate(events):
        if payload[0] == 0x90 | track.channel and payload[2]:
            active[payload[1]] = i
        elif payload[0] == 0x80 | track.channel:
            start = active.pop(payload[1], None)
            if start is not None:
                ends[start] = i

    volume = 127
    controller = 127
    sounding = False
    output: list[tuple[int, int, bytes]] = []
    note_count = 0
    master_positions = [(at, index) for at, index, _ in master_timeline]

    def velocity_at(tick: int, value: int) -> int:
        if master_mode is not None:
            latest = bisect_right(master_positions, (tick, track.channel)) - 1
            command = master_timeline[latest][2] if latest >= 0 else 127
            if master_mode == "v5_music":
                game_master = 2 * game_master_volume + 1
                master = (
                    ((2 * (command & 0x7F) + 1) * game_master) >> 8
                    if latest >= 0 else (255 * game_master) >> 8
                )
                value = ((value + (1 if value else 0)) * master) >> 8
            else:
                base = game_master_volume if master_mode == "v3v4_music" else 127
                value = max(0, value - (127 - base) - (127 - min(command, 127)))
        return fm_volume_velocity(value)

    for i, (tick, priority, payload) in enumerate(events):
        if payload[:2] == bytes((0xB0 | track.channel, 7)):
            volume = payload[2]
            if sounding:
                controller = velocity_at(tick, volume)
                output.append((tick, priority, bytes((0xB0 | track.channel, 7, controller))))
        elif payload[0] == 0x90 | track.channel and payload[2]:
            next_volume = bisect_right(volume_indices, i)
            changing = (
                i in ends
                and next_volume < len(volume_indices)
                and volume_indices[next_volume] < ends[i]
            )
            target = velocity_at(tick, volume)
            use_controller = changing or target == 0
            velocity = 127 if use_controller else target
            sounding = changing
            desired_controller = target if use_controller else 127
            if controller != desired_controller:
                controller = desired_controller
                output.append((tick, 1, bytes((0xB0 | track.channel, 7, controller))))
            output.append((tick, priority, bytes((payload[0], payload[1], velocity))))
            note_count += 1
        elif payload[0] == 0x80 | track.channel:
            output.append((tick, priority, payload))
            sounding = False
        else:
            output.append((tick, priority, payload))
    track.events = output
    track.note_count = note_count


def decode_track(
    data: bytes,
    start: int,
    track_index: int,
    name: str,
    pcm_notes_by_program: dict[int, int],
    stop_tick: int | None = None,
    version: str = "CPS1_V4.25",
    sequence_start: int = 0,
    used_pcm_programs: set[int] | None = None,
    instrument_transposes: Sequence[int] = (),
    global_timeline: Sequence[tuple[int, int]] = (),
    global_events: list[tuple[int, int]] | None = None,
    master_mode: MasterVolumeMode | None = None,
    game_master_volume: int = 127,
    master_timeline: Sequence[tuple[int, int, int]] = (),
    master_events: list[tuple[int, int, int]] | None = None,
) -> tuple[Track, list[tuple[int, int]]]:
    """Decode one track.

    Opcode 0x0A is shared by all tracks. ``global_events`` collects this
    track's (tick, value) changes; ``global_timeline`` supplies the merged,
    tick-sorted changes of the whole sequence.
    """
    channel = track_index % 16
    track = Track(name, channel)
    tempo_events: list[tuple[int, int]] = []
    pos = start
    tick = 0
    note_state = 0
    note_duration = 0xFF
    transpose = 0
    global_transpose = 0
    timeline_ticks = [at for at, _value in global_timeline]
    instrument_transpose = 0
    pitch_bend = 0
    tempo_ticks_per_iteration = 393
    loops = [0] * 4
    loop_offsets = [0] * 4
    forever_offsets: set[int] = set()
    tied_pitch: int | None = None
    held_note: int | None = None
    sample_channel = track_index >= 8
    sample_program = 0
    sample_velocity = NOTE_VELOCITY
    bends: list[tuple[int, float]] = []

    def emit_bend(at: int, semitones: float, priority: int = 1) -> None:
        bends.append((len(track.events), semitones))
        track.add(at, priority, bytes((0xE0 | channel, 0, 64)))

    def note_off(at: int, key: int, priority: int = 0) -> None:
        track.add(at, priority, bytes((0x80 | channel, key, 0)))

    for _ in range(MAX_STEPS):
        if stop_tick is not None and tick >= stop_tick:
            # This track was stretched to fill the whole sequence (an
            # infinite-loop track). Stop once the sequence length is reached,
            # mirroring VGMTrans deactivating forever-loop tracks at stopTime.
            break
        if pos >= len(data):
            break
        command_offset = pos
        status = data[pos]
        pos += 1
        if status >= 0x20:
            selector = ((status >> 5) & 7) - 1
            if note_state & 0x30 == 0:
                table = 1
            elif note_state & 0x10 == 0:
                table = 0
            else:
                note_state &= ~0x10
                table = 2
            if not 0 <= selector < 7:
                break
            delta = DELTA_TABLE[table][selector]
            if status & 0x1F:
                if sample_channel:
                    if version in ("CPS1_V5.00", "CPS1_V5.02"):
                        effective_program = (
                            (status & 0x1F) + OCTAVE_TABLE[note_state & 0x0F] - 1
                        )
                        effective_program = effective_program % 128
                    else:
                        effective_program = sample_program
                    if used_pcm_programs is not None:
                        used_pcm_programs.add(effective_program)
                    if effective_program not in pcm_notes_by_program:
                        tick += delta
                        continue
                    if sample_velocity == 0:
                        tick += delta
                        continue
                    key = pcm_notes_by_program[effective_program]
                else:
                    if timeline_ticks:
                        latest = bisect_right(timeline_ticks, tick) - 1
                        global_transpose = global_timeline[latest][1] if latest >= 0 else 0
                    key = max(
                        0,
                        min(
                            127,
                            (status & 0x1F) + OCTAVE_TABLE[note_state & 0x0F] + 11
                            + transpose + global_transpose + instrument_transpose,
                        ),
                    )
                duration = delta * note_duration >> 8
                is_tied = bool(note_state & 0x40) and not sample_channel
                if is_tied:
                    if held_note is None:
                        held_note = key
                        tied_pitch = key
                        emit_bend(tick, pitch_bend / 100)
                        track.add(tick, 2, bytes((0x90 | channel, held_note, NOTE_VELOCITY)))
                        track.note_count += 1
                    elif key != tied_pitch:
                        emit_bend(tick, (key - held_note) + pitch_bend / 100)
                        tied_pitch = key
                else:
                    if held_note is not None and key == tied_pitch:
                        note_off(tick + duration, held_note, 0 if duration else 3)
                        emit_bend(tick + duration, pitch_bend / 100, 1 if duration else 4)
                        held_note = None
                        tied_pitch = None
                    else:
                        if held_note is not None:
                            note_off(tick, held_note)
                            emit_bend(tick, pitch_bend / 100)
                        held_note = None
                        tied_pitch = None
                        velocity = sample_velocity if sample_channel else NOTE_VELOCITY
                        track.add(tick, 2, bytes((0x90 | channel, key, velocity)))
                        track.note_count += 1
                        note_off(tick + duration, key, 0 if duration else 3)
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
            if pos >= len(data):
                break
            note_state = (note_state & 0x97) | data[pos]
            pos += 1
        elif status == 0x05:
            if pos + 2 > len(data):
                break
            tempo_ticks_per_iteration = read_u16(data, pos)
            pos += 2
            if tempo_ticks_per_iteration:
                micros = round(((PPQN << 8) / tempo_ticks_per_iteration) / 62.5 * 1_000_000)
                # A MIDI meta tempo event is a 3-byte big-endian integer
                # (max 0xFFFFFF ≈ 16.7 s). Clamp any absurd value so the
                # SMF file remains valid and players can still render it.
                micros = max(1, min(0xFFFFFF, micros))
                tempo_events.append((tick, micros))
        elif status in (0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D):
            if pos >= len(data):
                break
            value = data[pos]
            pos += 1
            if status == 0x06:
                note_duration = value
            elif status == 0x07:
                if sample_channel:
                    attenuation = (32, 22, 16, 11, 8, 6, 4, 3, 2, 0, 0, 0, 0, 0, 0, 0)
                    sample_velocity = round(127 * attenuation[(8 - value) & 0x0F] / 32)
                else:
                    track.add(tick, 1, bytes((0xB0 | channel, 7, min(127, value))))
            elif status == 0x08:
                if sample_channel:
                    sample_program = value % 128
                    if used_pcm_programs is not None:
                        used_pcm_programs.add(sample_program)
                else:
                    program = value % 128
                    if program < len(instrument_transposes):
                        instrument_transpose = instrument_transposes[program]
                    else:
                        instrument_transpose = 0
                    track.add(tick, 1, bytes((0xC0 | channel, program)))
            elif status == 0x09:
                note_state = (note_state & 0xF8) | value
            elif status == 0x0A:
                global_transpose = signed_byte(value)
                if global_events is not None:
                    global_events.append((tick, global_transpose))
            elif status == 0x0B:
                transpose = signed_byte(value)
            elif status == 0x0C:
                raw = value >> 2
                pitch_bend = int(
                    (raw * 100 / 63) - (100 if raw >= 32 else 0)
                ) * FM_CHANNEL_DETUNE_SCALE
                if not sample_channel:
                    if held_note is not None and tied_pitch is not None:
                        emit_bend(tick, (tied_pitch - held_note) + pitch_bend / 100)
                    else:
                        emit_bend(tick, pitch_bend / 100)
            elif status == 0x0D:
                pass
        elif 0x0E <= status <= 0x11:
            loop_num = status - 0x0E
            if loops[loop_num] == 0 and loop_offsets[loop_num] == 0:
                if pos >= len(data):
                    break
                loop_offsets[loop_num] = pos
                loops[loop_num] = data[pos]
                pos += 1
            elif loop_offsets[loop_num] != pos:
                # VGMTrans simply stops the track when the loop re-syncs badly.
                break
            else:
                loops[loop_num] -= 1
                pos += 1
            if version in ("CPS1_V5.00", "CPS1_V5.02"):
                if pos >= len(data):
                    break
                if (data[pos] & 0x80) == 0:
                    jump_byte = data[pos]
                    pos += 1
                    jump = pos - jump_byte
                else:
                    if pos + 2 > len(data):
                        break
                    jump = pos + 2 + signed_u16(read_u16(data, pos))
                    pos += 2
            else:
                if pos + 2 > len(data):
                    break
                jump = read_u16(data, pos)
                pos += 2
                if not jump:
                    break
            if loops[loop_num] == 0:
                loop_offsets[loop_num] = 0
            else:
                pos = jump
        elif 0x12 <= status <= 0x15:
            loop_num = status - 0x12
            if loops[loop_num] - 1 == 0:
                loops[loop_num] = 0
                loop_offsets[loop_num] = 0
                if pos + 3 > len(data):
                    break
                note_state = (note_state & 0x97) | data[pos]
                pos += 1
                jump = read_u16(data, pos)
                if version in ("CPS1_V5.00", "CPS1_V5.02"):
                    pos += 2
                    pos += signed_u16(jump)
                else:
                    pos = jump
            else:
                pos += 3
        elif status == 0x16:
            if pos + 2 > len(data):
                break
            target = read_u16(data, pos)
            if version not in ("CPS1_V5.00", "CPS1_V5.02") and target == 0:
                break
            if stop_tick is None:
                # Measurement pass (VGMTrans FIND_DELTA_LENGTH): record the
                # loop length but do not repeat it here.
                if command_offset in forever_offsets:
                    break
                forever_offsets.add(command_offset)
            # else: stretch pass (CONVERT_TO_MIDI) — loop forever until the
            # stop_tick bound above terminates the track.
            if version in ("CPS1_V5.00", "CPS1_V5.02"):
                pos = pos + 2 + signed_u16(target)
            else:
                pos = target
        elif status == 0x17:
            break
        elif status == 0x18:
            if pos >= len(data):
                break
            pan = data[pos] * 4
            pos += 1
            track.add(tick, 1, bytes((0xB0 | channel, 10, min(pan, 127))))
        elif 0x19 <= status <= 0x23:
            if pos >= len(data):
                break
            if status == 0x1A and master_mode is not None and master_events is not None:
                if master_mode != "v5_music" and data[pos] > 127:
                    raise ValueError(f"invalid master volume at 0x{command_offset:x}")
                master_events.append((tick, track_index, data[pos]))
            pos += 1
        else:
            # Unknown opcode: stop decoding this track (VGMTrans behavior).
            break
    # Reaching MAX_STEPS without a break means the track loops forever;
    # return what we have decoded so far rather than failing the sequence.

    if held_note is not None:
        note_off(tick, held_note)
        emit_bend(tick, pitch_bend / 100)
    if not sample_channel:
        finish_pitch_bends(track, bends)
        move_fm_volume_to_velocity(track, master_mode, game_master_volume, master_timeline)
    return track, tempo_events


def decode_track_v1(
    data: bytes,
    start: int,
    track_index: int,
    name: str,
    stop_tick: int | None = None,
    instrument_transposes: Sequence[int] = (),
) -> tuple[Track, list[tuple[int, int]]]:
    """Decode the CPS1_V1.00 opcode set and little-endian loop targets."""
    channel = track_index % 16
    track = Track(name, channel)
    tempo_events: list[tuple[int, int]] = []
    pos = start
    tick = 0
    note_duration = 0
    cps0transpose = 0
    prog_num = -1
    loops = [0] * 3
    loop_offsets = [0] * 3
    forever_offsets: set[int] = set()
    shorten_delta = 0
    extend_delta = False
    tie_counter = 0
    held_note: int | None = None
    held_tie = False
    tied_pitch: int | None = None
    pitch_bend = 0
    bends: list[tuple[int, float]] = []

    def emit_bend(at: int, semitones: float) -> None:
        bends.append((len(track.events), semitones))
        track.add(at, 1, bytes((0xE0 | channel, 0, 64)))

    for _ in range(MAX_STEPS):
        if stop_tick is not None and tick >= stop_tick:
            break
        if pos >= len(data):
            break
        command_offset = pos
        status = data[pos]
        pos += 1

        if status >= 0x40:
            shift = max(0, ((status >> 5) & 7) - 2)
            delta = 3 << shift
            if shorten_delta > 0:
                delta = round(delta / 1.5)
                shorten_delta -= 1
            if extend_delta:
                delta += delta // 2
                extend_delta = False
            duration = max(1, (delta * note_duration >> 8) + 1 - 1)
            key = status & 0x1F
            if key == 0:
                if held_tie:
                    track.add(tick, 0, bytes((0x80 | channel, held_note or 0, 0)))
                    held_tie = False
                    held_note = None
                    tied_pitch = None
                    emit_bend(tick, pitch_bend / 100)
                tick += delta
                continue
            key += cps0transpose
            if 0 <= prog_num < len(instrument_transposes):
                key += instrument_transposes[prog_num]
            while key > 0x60:
                key -= 12
            while key < 0:
                key += 12
            key = min(127, max(0, key + 12))

            if tie_counter > 1:
                if not held_tie:
                    emit_bend(tick, pitch_bend / 100)
                    track.add(tick, 2, bytes((0x90 | channel, key, NOTE_VELOCITY)))
                    track.note_count += 1
                    held_note = key
                elif key != tied_pitch and held_note is not None:
                    emit_bend(tick, key - held_note + pitch_bend / 100)
                held_tie = True
                tied_pitch = key
                tie_counter -= 1
            else:
                if held_tie and held_note is not None:
                    if key != tied_pitch:
                        emit_bend(tick, key - held_note + pitch_bend / 100)
                    track.add(tick + duration, 0, bytes((0x80 | channel, held_note, 0)))
                    emit_bend(tick + duration, pitch_bend / 100)
                else:
                    track.add(tick, 2, bytes((0x90 | channel, key, NOTE_VELOCITY)))
                    track.note_count += 1
                    track.add(tick + duration, 0, bytes((0x80 | channel, key, 0)))
                held_tie = False
                held_note = None
                tied_pitch = None
            tick += delta
            continue

        if 0x20 <= status < 0x40:
            if status >= 0x30:
                shorten_delta = status & 0x0F
            else:
                tie_counter = (status & 0x0F) + 1
            continue

        if status == 0x00:
            if pos + 1 > len(data):
                break
            tempo_byte = data[pos]
            pos += 1
            tempo_value = (((tempo_byte + 0x80) & 0xFF) >> 3) << 8
            tempo_value |= ((((tempo_byte + 0x80) & 0xFF) >> 2) << 7) & 0xFF
            micros = max(1, min(0xFFFFFF, tempo_value << 7))
            tempo_events.append((tick, micros))
        elif status == 0x01:
            if pos >= len(data):
                break
            note_duration = data[pos]
            pos += 1
        elif status == 0x02:
            loop_num = 0
            if loops[loop_num] == 1:
                loops[loop_num] = 0
                pos = read_u16_le(data, pos)
            else:
                pos += 2
        elif status in (0x03, 0x04, 0x05):
            loop_num = status - 0x03
            if pos + 3 > len(data):
                break
            count = data[pos]
            pos += 1
            target = read_u16_le(data, pos)
            pos += 2
            if count == 0:
                if command_offset in forever_offsets:
                    break
                forever_offsets.add(command_offset)
                pos = target
            elif loops[loop_num] == 0:
                loops[loop_num] = count
                loop_offsets[loop_num] = target
                pos = target
            else:
                loops[loop_num] -= 1
                if loops[loop_num] == 0:
                    loops[loop_num] = 0
                    loop_offsets[loop_num] = 0
                else:
                    pos = target
        elif status == 0x06:
            extend_delta = True
        elif status == 0x07:
            if pos >= len(data):
                break
            cps0transpose = signed_byte(data[pos])
            pos += 1
        elif status == 0x08:
            if pos >= len(data):
                break
            pitchbend = data[pos] >> 2
            pos += 1
            pitch_bend = int((pitchbend * 100 / 63) - (100 if pitchbend >= 32 else 0))
            offset = tied_pitch - held_note if held_note is not None and tied_pitch is not None else 0
            emit_bend(tick, offset + pitch_bend / 100)
        elif status == 0x09:
            pos += 1
        elif status == 0x0A:
            pos += 1
        elif status == 0x0B:
            pos += 2
        elif status == 0x0C:
            if pos >= len(data):
                break
            prog_num = data[pos] % 128
            pos += 1
            track.add(tick, 1, bytes((0xC0 | channel, prog_num)))
        elif status == 0x0D:
            if pos >= len(data):
                break
            volume = max(0, min(127, 0x7F + signed_byte(data[pos])))
            pos += 1
            track.add(tick, 1, bytes((0xB0 | channel, 7, volume)))
        elif status == 0x0E:
            pos += 1
        elif status == 0x0F:
            break
        else:
            break

    if held_tie and held_note is not None:
        track.add(tick, 0, bytes((0x80 | channel, held_note, 0)))
        emit_bend(tick, pitch_bend / 100)
    finish_pitch_bends(track, bends)
    move_fm_volume_to_velocity(track)
    return track, tempo_events


def decode_sequence(
    data: bytes,
    start: int,
    title: str,
    pcm_notes_by_program: dict[int, int],
    version: str = "CPS1_V4.25",
    used_pcm_programs: set[int] | None = None,
    instrument_transposes: Sequence[int] = (),
    game_master_volume: int = 127,
) -> tuple[list[Track], list[tuple[int, int]]]:
    if start >= len(data) or data[start] & 0x80:
        raise ValueError(f"invalid sequence header at 0x{start:x}")
    if not 0 <= game_master_volume <= 127:
        raise ValueError(f"invalid game master volume: {game_master_volume}")
    max_tracks = 8 if version == "CPS1_V1.00" else 12
    read_sequence_u16 = read_u16_le if version == "CPS1_V1.00" else read_u16
    # Some entries are placeholders: a valid flag byte but all 12 track
    # pointers zero (e.g. Final Fight BGM 3, code 0x42). Treat them as an
    # empty sequence instead of a failure, matching VGMTrans behavior.
    if all(read_sequence_u16(data, start + 1 + index * 2) == 0 for index in range(max_tracks)):
        print(f"  warning: {title}: all track pointers empty (skipped)")
        return [], []
    pcm_track = Track("PCM (Channel 10)", 9)
    has_pcm_tracks = False
    tempo_events: list[tuple[int, int]] = []

    # Validate and gather the valid track pointers first.
    entries: list[tuple[int, int]] = []  # (track_index, pointer)
    for index in range(max_tracks):
        pointer = read_sequence_u16(data, start + 1 + index * 2)
        if pointer == 0:
            continue
        if version in ("CPS1_V5.00", "CPS1_V5.02"):
            pointer += start
        if pointer >= len(data):
            print(
                f"  warning: {title}: invalid track {index + 1} pointer "
                f"0x{pointer:x}; skipping track"
            )
            continue
        # Track pointers that fall in the 0xFF padding beyond the actual
        # code content (e.g. Final Fight Phone 2 track 0 @ 0x9108 where the
        # real content ends at 0x07FF) would otherwise decode as thousands
        # of spurious note-ons and balloon the MIDI output to several MB.
        # Detect this by checking whether the first 16 bytes are all 0xFF.
        if all(b == 0xFF for b in data[pointer : pointer + 16]):
            print(
                f"  warning: {title}: track {index + 1} pointer 0x{pointer:x} "
                f"in 0xFF padding; skipping track"
            )
            continue
        entries.append((index, pointer))

    def decode(
        index: int,
        pointer: int,
        stop: int | None,
        global_timeline: Sequence[tuple[int, int]] = (),
        master_timeline: Sequence[tuple[int, int, int]] = (),
    ) -> tuple[Track, list[tuple[int, int]]]:
        name = f"Track {index + 1:02d}"
        if version == "CPS1_V1.00":
            return decode_track_v1(
                data, pointer, index, name, stop, instrument_transposes
            )
        events: list[tuple[int, int]] = []
        master_events: list[tuple[int, int, int]] = []
        master_mode: MasterVolumeMode | None = None
        if version in ("CPS1_V3.50", "CPS1_V4.25"):
            master_mode = "v3v4_music" if data[start] == 0 else "v3v4_effect"
        elif version in ("CPS1_V5.00", "CPS1_V5.02") and data[start] == 0:
            master_mode = "v5_music"
        result = decode_track(
            data, pointer, index, name, pcm_notes_by_program, stop, version,
            start, used_pcm_programs, instrument_transposes, global_timeline, events,
            master_mode, game_master_volume, master_timeline, master_events,
        )
        global_by_track[index] = events
        master_by_track[index] = master_events
        return result

    global_by_track: dict[int, list[tuple[int, int]]] = {}
    master_by_track: dict[int, list[tuple[int, int, int]]] = {}

    # --- Pass 1 (measurement): decode every track once (no stretching) to
    # learn the whole-sequence length, VGMTrans's FIND_DELTA_LENGTH pass.
    measured: list[tuple[int, int, Track, list[tuple[int, int]]]] = []
    for index, pointer in entries:
        try:
            track, tempos = decode(index, pointer, None)
        except ValueError as exc:
            print(
                f"  warning: {title}: track {index + 1} at 0x{pointer:x} "
                f"failed to decode ({exc}); skipping track"
            )
            continue
        measured.append((index, pointer, track, tempos))

    stop_tick = max((track_length(t) for _i, _p, t, _t in measured), default=0)

    # --- Pass 2 (stretch): re-decode any infinite-loop track (a ``0x16`` /
    # Loop Always) up to the whole-sequence length so its repeating phrase
    # fills the song. This mirrors VGMTrans's CONVERT_TO_MIDI pass, where
    # forever-loop tracks repeat until stopTime (= max track length).
    stretched: list[tuple[int, int, Track, list[tuple[int, int]], int | None]] = []
    for index, pointer, _track, tempos in measured:
        track = _track
        track_stop: int | None = None
        if index < 8 and track_uses_forever_loop(data, pointer, version, start):
            try:
                track, _ = decode(index, pointer, stop_tick)
                track_stop = stop_tick
            except ValueError as exc:
                print(
                    f"  warning: {title}: track {index + 1} at 0x{pointer:x} "
                    f"failed to stretch ({exc}); using measured track"
                )
        stretched.append((index, pointer, track, tempos, track_stop))

    # --- Pass 3 (global transpose): 0x0A affects every track, so re-decode the
    # FM tracks against the merged changes of the whole sequence.
    global_timeline = sorted(
        (event for index in sorted(global_by_track) for event in global_by_track[index]),
        key=lambda event: event[0],
    )
    master_timeline = sorted(
        (event for events in master_by_track.values() for event in events),
        key=lambda event: (event[0], event[1]),
    )
    tracks: list[Track] = []
    for index, pointer, track, tempos, track_stop in stretched:
        if (global_timeline or master_timeline) and index < 8:
            track, _ = decode(index, pointer, track_stop, global_timeline, master_timeline)
        if index >= 8:
            has_pcm_tracks = True
            pcm_track.note_count += track.note_count
            for tick, priority, payload in track.events:
                if payload[0] < 0xF0:
                    payload = bytes(((payload[0] & 0xF0) | 9,)) + payload[1:]
                pcm_track.add(tick, priority, payload)
        else:
            for controller, value in (
                (101, 0), (100, 0), (6, track.pitch_bend_semitones),
                (38, track.pitch_bend_cents), (101, 127), (100, 127)
            ):
                track.add(0, 0, bytes((0xB0 | track.channel, controller, value)))
            tracks.append(track)
        tempo_events.extend(tempos)
    if has_pcm_tracks:
        tracks.append(pcm_track)
    if not tracks:
        print(f"  warning: {title}: no track decoded any events (skipped)")
    return tracks, tempo_events


def track_uses_forever_loop(
    data: bytes,
    start: int,
    version: str = "CPS1_V4.25",
    sequence_start: int = 0,
) -> bool:
    """Return True if the track starting at ``start`` reaches a ``0x16``
    (Loop Always) opcode, i.e. it loops infinitely until the sequence ends.

    We follow the actual control flow (jumps included) rather than scanning
    raw bytes, so a ``0x16`` sitting inside unrelated data is not a false
    positive. This mirrors VGMTrans, which re-decodes forever-loop tracks up
    to the whole sequence length in the CONVERT_TO_MIDI pass.
    """
    operand_size = {
        0x00: 0, 0x01: 0, 0x02: 0, 0x03: 0, 0x04: 1, 0x05: 2, 0x06: 1,
        0x07: 1, 0x08: 1, 0x09: 1, 0x0A: 1, 0x0B: 1, 0x0C: 1, 0x0D: 1,
        0x18: 1, 0x19: 1, 0x1A: 1, 0x1B: 1, 0x1C: 1, 0x1D: 1, 0x1E: 1,
        0x1F: 1, 0x20: 1, 0x21: 1, 0x22: 1, 0x23: 1,
    }
    pos = start
    seen: set[int] = set()
    for _ in range(MAX_STEPS):
        if pos >= len(data) or pos in seen:
            return False
        seen.add(pos)
        status = data[pos]
        if status >= 0x20:
            pos += 1
            continue
        if version == "CPS1_V1.00":
            if status in (0x03, 0x04, 0x05):
                if pos + 3 > len(data):
                    return False
                count = data[pos + 1]
                target = read_u16_le(data, pos + 2)
                if count == 0:
                    return True
                pos = target
                continue
            if status == 0x0F:
                return False
            if status in operand_size:
                pos += 1 + operand_size[status]
                continue
            return False
        if 0x0E <= status <= 0x11:
            if version in ("CPS1_V5.00", "CPS1_V5.02"):
                operand = pos + 2
                if operand >= len(data):
                    return False
                if (data[operand] & 0x80) == 0:
                    pos = operand + 1 - data[operand]
                else:
                    pos = operand + 2 + signed_u16(read_u16(data, operand))
            else:
                target = read_u16(data, pos + 2)
                if target == 0:
                    return False
                pos = target
            continue
        if 0x12 <= status <= 0x15:
            if version in ("CPS1_V5.00", "CPS1_V5.02"):
                if pos + 4 > len(data):
                    return False
                jump = read_u16(data, pos + 2)
                pos += 4
                pos += signed_u16(jump)
            else:
                pos = read_u16(data, pos + 2)
            continue
        if status == 0x16:
            if version in ("CPS1_V5.00", "CPS1_V5.02"):
                if pos + 3 > len(data):
                    return False
                pos = pos + 3 + signed_u16(read_u16(data, pos + 1))
            return True
        if status == 0x17:
            return False
        if status in operand_size:
            pos += 1 + operand_size[status]
            continue
        # Unknown opcode: stop (matches decode_track).
        return False
    return False


def track_length(track: Track) -> int:
    ticks = [tick for tick, _priority, _payload in track.events]
    return max(ticks) if ticks else 0


def safe_filename(title: str) -> str:
    result = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")
    return result or "untitled"


def convert_game(
    xml_path: Path,
    output_dir: Path | None = None,
    wav_dir: Path | None = None,
    vm5_output: Path | None = None,
    opm_output: Path | None = None,
    merge_fm_channels: bool = False,
) -> None:
    game = read_game(xml_path)
    data = load_rom(game)
    if cps1_key_scaling(data, game.version) is None:
        print(
            "  warning: FM key scaling is not verified for this driver; "
            "voice exports retain the previous fixed-TL approximation"
        )

    tables = game.tables_offset

    # PCM sample decoding happens after sequence analysis so only samples used
    # by valid (non-one-shot) sequences are written.
    pcm_rom = load_pcm_rom(game)
    pcm_samples = decode_pcm_samples(pcm_rom)

    destination = output_dir or MIDI_DIR / game.archive
    destination.mkdir(parents=True, exist_ok=True)

    try:
        sequence_table, num_seqs, _instrument_table = resolve_table_layout(
            data, tables, game.version
        )
    except ValueError:
        raise
    table_codes = num_seqs
    if table_codes == 0:
        table_codes = min(256, max(game.titles, default=0) + 1)
    if sequence_table + table_codes * 2 > len(data):
        raise ValueError(f"CPS-1 sequence pointer table at 0x{tables:x} extends past the code ROM")

    # Build PCM program→note mapping.
    try:
        pcm_notes_by_program = build_pcm_notes_by_program(
            data, tables, pcm_samples, game.version
        )
    except ValueError:
        pcm_notes_by_program = {}

    # These drivers add the first instrument record byte to every FM note.
    instrument_transposes: list[int] = []
    if game.version in ("CPS1_V1.00", "CPS1_V3.50", "CPS1_V4.25"):
        instrument_transposes = [
            signed_byte(record[0])
            for record in load_cps1_instruments(data, tables, game.version)
        ]

    if game.version in ("CPS1_V3.50", "CPS1_V4.25"):
        game_master_volume = data[tables + 1]
    elif game.version in ("CPS1_V5.00", "CPS1_V5.02"):
        game_master_volume = data[sequence_table - (1 if game.version == "CPS1_V5.00" else 2)]
    else:
        game_master_volume = 127
    # Attempt to decode every title.
    decoded: list[tuple[int, str, list[Track], list[tuple[int, int]]]] = []
    used_pcm_programs: set[int] = set()
    failure: str | None = None
    for code, title in game.titles.items():
        if code >= table_codes:
            # Code is beyond the valid sequence table (numSeqs). It has no FM
            # sequence; its pointer lands in the instrument table. Skip it.
            print(
                f"  warning: 0x{code:02x} {title}: outside the sequence "
                f"table (numSeqs=0x{table_codes:02x}); no FM sequence, skipped"
            )
            continue
        if game.version == "CPS1_V1.00":
            sequence_start = read_u16_le(data, sequence_table + code * 2)
        else:
            sequence_start = read_u16(data, sequence_table + code * 2)
        if sequence_start == 0:
            continue
        if sequence_start >= len(data) or data[sequence_start] & 0x80:
            continue
        try:
            tracks, tempos = decode_sequence(
                data,
                sequence_start,
                title,
                pcm_notes_by_program,
                game.version,
                used_pcm_programs,
                instrument_transposes,
                game_master_volume,
            )
        except ValueError as exc:
            failure = f"0x{code:02x} {title}: {exc}"
            break
        if not any(track.note_count for track in tracks):
            print(
                f"  warning: 0x{code:02x} {title}: decoded sequence "
                f"contains no notes (skipped)"
            )
            continue
        decoded.append((code, title, tracks, tempos))

    if failure is not None:
        raise ValueError(failure)
    # The XML legitimately contains PCM one-shots (flag bit 7) and empty
    # placeholder entries that do not produce MIDI output.
    if not decoded:
        raise ValueError(f"0x{tables:x} explained no titles")

    fm_programs: set[int] = set()
    for _code, _title, tracks, _tempos in decoded:
        fm_programs.update(used_fm_programs(tracks))
    if any(program >= VM5_PROGRAM_COUNT for program in fm_programs):
        raise ValueError("YM2151 program 127 is outside the supported voice table")

    source_instruments = load_cps1_instruments(data, tables, game.version)
    invalid_programs = sorted(
        program for program in fm_programs if program >= len(source_instruments)
    )
    if invalid_programs:
        raise ValueError(
            f"YM2151 program numbers outside the instrument table: {invalid_programs}"
        )
    split_programs = {
        program for program in fm_programs
        if (source_instruments[program][5] & 0x07) in (2, 3, 5, 6)
    }
    if len(fm_programs) + len(split_programs) > 128:
        raise ValueError("VM5 library exceeds the 128 voice-record limit after split voices")
    if merge_fm_channels:
        decoded = [
            (code, title, merge_fm_tracks(tracks), tempos)
            for code, title, tracks, tempos in decoded
        ]
    if split_programs:
        decoded = [
            (
                code,
                title,
                duplicate_split_tracks(tracks, split_programs),
                tempos,
            )
            for code, title, tracks, tempos in decoded
        ]

    used_sample_indices = used_pcm_sample_indices(
        pcm_samples,
        pcm_notes_by_program,
        used_pcm_programs,
    )
    pcm_output_dir = wav_dir or WAV_DIR / game.archive
    pcm_sample_count = write_pcm_wavs(
        pcm_samples,
        pcm_output_dir,
        used_sample_indices,
    )
    print(
        f"Extracted {pcm_sample_count} used PCM WAV files "
        f"to {pcm_output_dir}"
    )

    print(f"Using CPS-1 tables offset 0x{tables:x} ({len(decoded)} sequences)")
    voice_path = vm5_output or BASE_DIR / "voices" / f"{game.archive}.vm5"
    try:
        program_count = write_vm5_library(
            data, tables, voice_path, game.version, fm_programs, split_programs
        )
        print(f"Wrote {program_count} VM5 voice records to {voice_path}")
    except ValueError as exc:
        if split_programs:
            raise
        print(f"Skipping VM5 voice export: {exc}")
    opm_path = opm_output or BASE_DIR / "voices" / f"{game.archive}.opm"
    try:
        opm_count = write_opm_library(data, tables, game.archive, opm_path, game.version, fm_programs)
        print(f"Wrote {opm_count} YM2151 OPM voice definitions to {opm_path}")
    except ValueError as exc:
        print(f"Skipping OPM voice export: {exc}")

    for code, title, tracks, tempos in decoded:
        midi = make_midi(tracks, tempos, 24 if game.version == "CPS1_V1.00" else PPQN)
        output = destination / f"{code:02x}_{safe_filename(title)}.mid"
        output.write_bytes(midi)
        print(f"{output.name}: {len(tracks)} tracks, {sum(t.note_count for t in tracks)} notes")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_xml", type=Path, help="game metadata XML file")
    parser.add_argument("--output-dir", type=Path, help="directory for generated MIDI files")
    parser.add_argument("--wav-dir", type=Path, help="directory for extracted PCM WAV files")
    parser.add_argument("--vm5-output", type=Path, help="path for the generated MA-5 VM5 voice library")
    parser.add_argument("--opm-output", type=Path, help="path for the generated YM2151 OPM voice definitions")
    parser.add_argument(
        "--merge-fm-channels", action="store_true",
        help="conservatively merge compatible FM channels",
    )
    arguments = parser.parse_args()
    convert_game(
        arguments.game_xml,
        arguments.output_dir,
        arguments.wav_dir,
        arguments.vm5_output,
        arguments.opm_output,
        arguments.merge_fm_channels,
    )


if __name__ == "__main__":
    main()

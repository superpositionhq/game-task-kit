"""Unit tests for the pure-Python Unreal .utrace audio parser and probes.audio_events()."""
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock

GRADER_DIR = Path(__file__).resolve().parents[1] / "task-from-game/template/tests/grader"
sys.path.insert(0, str(GRADER_DIR))

import probes
import utrace_parser


def _encode_schema_record(tid: int, logger: str, event: str, flags: int, fields: list[tuple]) -> bytes:
    """Build one channel-0 schema record matching the 2CRT v4.7 layout."""
    lb = logger.encode("utf-8")
    eb = event.encode("utf-8")
    f_specs = bytearray()
    f_names = bytearray()
    for name, offset, size, typ, a, sub in fields:
        nb = name.encode("utf-8")
        f_specs.extend(struct.pack("<BBHHBB", a, sub, offset, size, typ, len(nb)))
        f_names.extend(nb)
    body = struct.pack("<HBBBB", tid, len(fields), flags, len(lb), len(eb))
    body += bytes(f_specs) + lb + eb + bytes(f_names)
    return struct.pack("<HH", 0, len(body)) + body


def _encode_uid(uid: int) -> bytes:
    if uid < 128:
        return bytes([uid << 1])
    low = ((uid & 0x7F) << 1) | 1
    high = uid >> 7
    return bytes([low, high])


def _encode_aux_field(field_index: int, payload: bytes, chunk_size: int | None = None) -> bytes:
    out = bytearray()
    step = chunk_size or max(1, len(payload))
    for i in range(0, len(payload), step):
        chunk = payload[i : i + step]
        code = ((len(chunk) << 5) | (field_index & 31)) << 8
        out.extend(struct.pack("<I", code | 2))
        out.extend(chunk)
    return bytes(out)


def _lz4_compress_literals_only(data: bytes) -> bytes:
    """Encode data as a valid LZ4 block with a single literal run (no matches)."""
    if not data:
        return b""
    lit_len = len(data)
    if lit_len < 15:
        header = bytes([lit_len << 4])
    else:
        rem = lit_len - 15
        header = bytearray([0xF0])
        while rem >= 255:
            header.append(255)
            rem -= 255
        header.append(rem)
        header = bytes(header)
    return header + data


def _packet(channel_id: int, payload: bytes, *, compressed: bool = False) -> bytes:
    tag = channel_id & 0x3FFF
    if compressed:
        tag |= 0x8000
        comp = _lz4_compress_literals_only(payload)
        body = struct.pack("<H", len(payload)) + comp
    else:
        body = payload
    return struct.pack("<HH", 4 + len(body), tag) + body


def _build_synthetic_utrace(
    *,
    epoch: int = 1_000_000,
    hz: int = 10_000_000,
    frames: list[int] | None = None,
    sounds: list[tuple[int, int, int, str, str]] | None = None,
    compress_thread: bool = False,
    compress_schema: bool = False,
    extended_uid: bool = False,
    split_aux_chunks: bool = False,
) -> bytes:
    """Construct a valid synthetic 2CRT v4.7 Unreal .utrace binary blob."""
    start_tid = 16
    frame_tid = 17
    audio_tid = 150 if extended_uid else 18

    chan0 = b"".join(
        [
            _encode_schema_record(
                start_tid,
                "$Trace",
                "NewTrace",
                4,
                [("StartCycle", 0, 8, 3, 0, 0), ("CycleFrequency", 8, 8, 3, 0, 0)],
            ),
            _encode_schema_record(
                frame_tid,
                "Misc",
                "BeginFrame",
                0,
                [("Cycle", 0, 8, 3, 0, 0), ("FrameType", 8, 1, 0, 0, 0)],
            ),
            _encode_schema_record(
                audio_tid,
                "Audio",
                "SoundStart",
                2,
                [
                    ("DeviceId", 0, 4, 2, 0, 0),
                    ("Timestamp", 4, 8, 3, 0, 0),
                    ("PlayOrder", 12, 4, 2, 0, 0),
                    ("AssetPath", 16, 0, 137, 0, 0),
                    ("EventLogName", 16, 0, 137, 0, 0),
                    ("SoundClassName", 16, 0, 137, 0, 0),
                ],
            ),
        ]
    )

    thread_stream = bytearray()
    # Emit NewTrace (flags=4 -> no serial, no aux)
    thread_stream.extend(_encode_uid(start_tid))
    thread_stream.extend(struct.pack("<QQ", epoch, hz))
    # Sync marker uid=4 (0 bytes) and uid=8 (7 bytes) to exercise skip logic
    thread_stream.extend(_encode_uid(4))
    thread_stream.extend(_encode_uid(8) + b"\x00" * 7)

    # Emit game frames (FrameType=0) and one render frame (FrameType=1, ignored)
    for cycle in (frames if frames is not None else [1_000_000, 1_500_000, 2_000_000]):
        thread_stream.extend(_encode_uid(frame_tid))
        thread_stream.extend(b"\x01\x02\x03")  # 3-byte serial header (flags & 4 == 0)
        thread_stream.extend(struct.pack("<QB", cycle, 0))
    # Render frame should not count toward game_frames
    thread_stream.extend(_encode_uid(frame_tid))
    thread_stream.extend(b"\x01\x02\x03")
    thread_stream.extend(struct.pack("<QB", epoch + 250_000, 1))

    # Emit Audio.SoundStart events (flags=2 -> serial + aux)
    for cycle, device, play_order, asset, sound_class in (sounds or []):
        thread_stream.extend(_encode_uid(audio_tid))
        thread_stream.extend(b"\x0a\x0b\x0c")  # 3-byte serial header
        thread_stream.extend(struct.pack("<IQI", device, cycle, play_order))
        asset_bytes = asset.encode("utf-16-le")
        class_bytes = sound_class.encode("utf-16-le")
        chunk = 6 if split_aux_chunks else None
        if asset_bytes:
            thread_stream.extend(_encode_aux_field(3, asset_bytes, chunk_size=chunk))
        if class_bytes:
            thread_stream.extend(_encode_aux_field(5, class_bytes, chunk_size=chunk))
        thread_stream.append(6)  # aux terminator

    # Valid channel 1 (important events) with an unrelated tag
    chan1 = struct.pack("<HH", 99, 2) + b"\xaa\xbb"

    # 2CRT header: magic (4) + meta_len (2) + meta_bytes + version (2)
    meta = b"UE58"
    header = b"2CRT" + struct.pack("<H", len(meta)) + meta + b"\x04\x07"
    return (
        header
        + _packet(0, chan0, compressed=compress_schema)
        + _packet(1, chan1, compressed=False)
        + _packet(2, bytes(thread_stream), compressed=compress_thread)
    )


class TestLZ4PureDecompressor(unittest.TestCase):
    def test_literals_only_short_and_extended(self):
        # Short literals (< 15)
        raw = b"hello world"
        comp = _lz4_compress_literals_only(raw)
        self.assertEqual(utrace_parser.lz4_decompress_block_pure(comp, len(raw)), raw)

        # Extended literal length (> 270 bytes -> multiple 255 length bytes)
        big = bytes(range(256)) * 2 + b"tail"
        comp_big = _lz4_compress_literals_only(big)
        self.assertEqual(utrace_parser.lz4_decompress_block_pure(comp_big, len(big)), big)

    def test_match_copy_and_overlapping_rle(self):
        # Literal "ABCD" (len=4), match offset=4, match_len=4 (token low nibble=0 -> 4)
        # Then literal "Z" (len=1)
        block = bytes([0x40]) + b"ABCD" + struct.pack("<H", 4) + bytes([0x10]) + b"Z"
        self.assertEqual(utrace_parser.lz4_decompress_block_pure(block, 9), b"ABCDABCDZ")

        # Overlapping RLE match: literal "AB" (len=2), offset=2, match_len=19 (low=15, ext=0) -> "AB" + 19 bytes of ABAB...
        rle = bytes([0x2F]) + b"AB" + struct.pack("<H", 2) + bytes([0])
        expected = b"AB" + (b"AB" * 10)[:19]
        self.assertEqual(utrace_parser.lz4_decompress_block_pure(rle, len(expected)), expected)

    def test_malformed_lz4_rejected(self):
        # Output size mismatch
        comp = _lz4_compress_literals_only(b"abc")
        with self.assertRaises(ValueError):
            utrace_parser.lz4_decompress_block_pure(comp, 4)
        # Zero match offset
        bad_off = bytes([0x10]) + b"A" + struct.pack("<H", 0)
        with self.assertRaises(ValueError):
            utrace_parser.lz4_decompress_block_pure(bad_off, 5)
        # Match offset exceeding output buffer
        bad_off2 = bytes([0x10]) + b"A" + struct.pack("<H", 10)
        with self.assertRaises(ValueError):
            utrace_parser.lz4_decompress_block_pure(bad_off2, 5)
        # Truncated literals
        with self.assertRaises(ValueError):
            utrace_parser.lz4_decompress_block_pure(bytes([0x50]) + b"ab", 5)


class TestUtraceParser(unittest.TestCase):
    def test_parse_uncompressed_and_lz4_compressed_synthetic_trace(self):
        sounds = [
            (900_000, 1, 1, "/Game/Audio/SFX_Boot.SFX_Boot", "SFX"),        # before frame 0 -> game_tick None
            (2_200_000, 1, 3, "/Game/Audio/SFX_Jump.SFX_Jump", "SFX"),      # out of order cycle -> sorted last
            (1_600_000, 2, 2, "/Game/Audio/MUS_Stage.MUS_Stage", "Music"),  # after frame 1 -> game_tick 1
        ]
        for compressed in (False, True):
            blob = _build_synthetic_utrace(
                frames=[1_000_000, 1_500_000, 2_000_000],
                sounds=sounds,
                compress_thread=compressed,
                compress_schema=compressed,
                extended_uid=compressed,
                split_aux_chunks=compressed,
            )
            rows, frame_count, summary = utrace_parser.parse_utrace_bytes(
                blob, decompress=utrace_parser.lz4_decompress_block_pure
            )
            self.assertEqual(frame_count, 3)
            self.assertEqual(summary, "3 game frames, 3 sound starts\n")
            self.assertEqual(len(rows), 3)
            # Sorted by cycle timestamp
            self.assertEqual(
                [r["asset"] for r in rows],
                [
                    "/Game/Audio/SFX_Boot.SFX_Boot",
                    "/Game/Audio/MUS_Stage.MUS_Stage",
                    "/Game/Audio/SFX_Jump.SFX_Jump",
                ],
            )
            # Exact 7 fields
            expected_keys = {"event", "asset", "sound_class", "game_tick", "trace_s", "device", "play_order"}
            for row in rows:
                self.assertEqual(set(row.keys()), expected_keys)
                self.assertEqual(row["event"], "sound_start")
            self.assertIsNone(rows[0]["game_tick"])
            self.assertEqual(rows[1]["game_tick"], 1)
            self.assertEqual(rows[2]["game_tick"], 2)
            self.assertAlmostEqual(rows[0]["trace_s"], -0.01, places=6)
            self.assertAlmostEqual(rows[1]["trace_s"], 0.06, places=6)
            self.assertAlmostEqual(rows[2]["trace_s"], 0.12, places=6)
            self.assertEqual(rows[1]["device"], 2)
            self.assertEqual(rows[1]["sound_class"], "Music")

    def test_empty_sounds_trace_and_cli_jsonl_output(self):
        blob = _build_synthetic_utrace(frames=[1_000_000, 2_000_000], sounds=[])
        with tempfile.TemporaryDirectory() as tmp:
            trace_file = Path(tmp) / "silent.utrace"
            trace_file.write_bytes(blob)
            rows, frame_count, summary = utrace_parser.parse_utrace(trace_file)
            self.assertEqual(rows, [])
            self.assertEqual(frame_count, 2)
            self.assertEqual(summary, "2 game frames, 0 sound starts\n")

            # CLI with sounds
            blob2 = _build_synthetic_utrace(
                frames=[1_000_000, 2_000_000],
                sounds=[(1_250_000, 1, 7, "/Game/Audio/SFX_Hit", "SFX")],
            )
            trace_file2 = Path(tmp) / "hit.utrace"
            trace_file2.write_bytes(blob2)
            stdout, stderr = io.StringIO(), io.StringIO()
            with mock.patch.object(sys, "stdout", stdout), mock.patch.object(sys, "stderr", stderr):
                rc = utrace_parser.main([str(trace_file2)])
            self.assertEqual(rc, 0)
            self.assertEqual(stderr.getvalue(), "2 game frames, 1 sound starts\n")
            parsed = json.loads(stdout.getvalue().strip())
            self.assertEqual(parsed["asset"], "/Game/Audio/SFX_Hit")
            self.assertEqual(parsed["play_order"], 7)
            self.assertEqual(parsed["game_tick"], 0)

    def test_malformed_and_empty_traces_rejected(self):
        for bad in (
            b"",
            b"BAD!",
            b"2CRT\x00\x00\x04\x06",  # wrong protocol version
            b"2CRT\x00\x00\x04\x07\x02\x00\x00\x00",  # packet size < 4
            b"2CRT\x00\x00\x04\x07\x10\x00\x00\x00abc",  # truncated packet
            b"2CRT\x00\x00\x04\x07",  # missing schema channel 0
        ):
            with self.assertRaises(ValueError):
                utrace_parser.parse_utrace_bytes(bad)

        # Zero game frames rejected
        blob_no_frames = _build_synthetic_utrace(frames=[], sounds=[])
        with self.assertRaises(ValueError):
            utrace_parser.parse_utrace_bytes(blob_no_frames)

        # CLI returns exit code 1 on corrupt file, 2 on bad args
        with tempfile.TemporaryDirectory() as tmp:
            bad_file = Path(tmp) / "corrupt.utrace"
            bad_file.write_bytes(b"not a trace")
            stderr = io.StringIO()
            with mock.patch.object(sys, "stderr", stderr):
                self.assertEqual(utrace_parser.main([str(bad_file)]), 1)
                self.assertEqual(utrace_parser.main([]), 2)

    def test_probes_audio_events_from_utrace_jsonl_bytes_and_filters(self):
        blob = _build_synthetic_utrace(
            frames=[1_000_000, 2_000_000, 3_000_000],
            sounds=[
                (1_500_000, 1, 1, "/Game/Audio/SFX_Jump", "SFX"),
                (2_500_000, 1, 2, "/Game/Audio/SFX_Land", "SFX"),
                (3_500_000, 2, 3, "/Game/Audio/MUS_Main", "Music"),
            ],
            compress_thread=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            trace_file = Path(tmp) / "run.utrace"
            trace_file.write_bytes(blob)

            # From .utrace path
            all_rows = probes.audio_events(trace_file)
            self.assertEqual(len(all_rows), 3)

            # Filter by asset substring, time window, sound_class, device
            jumps = probes.audio_events(trace_file, asset="jump", after=0.0, until=0.1)
            self.assertEqual(len(jumps), 1)
            self.assertEqual(jumps[0]["play_order"], 1)

            music = probes.audio_events(trace_file, sound_class="music", device=2)
            self.assertEqual(len(music), 1)
            self.assertEqual(music[0]["asset"], "/Game/Audio/MUS_Main")

            # From JSONL file
            jsonl_file = Path(tmp) / "audio.jsonl"
            jsonl_file.write_text(utrace_parser.format_jsonl(all_rows), encoding="utf-8")
            from_jsonl = probes.audio_events(jsonl_file, after=0.1, until=0.3)
            self.assertEqual([r["play_order"] for r in from_jsonl], [2, 3])

            # From raw bytes
            from_bytes = probes.audio_events(blob, asset=lambda a: a.endswith("_Land"))
            self.assertEqual(len(from_bytes), 1)
            self.assertEqual(from_bytes[0]["game_tick"], 1)

            # From already-parsed rows
            from_rows = probes.audio_events(all_rows, device=1)
            self.assertEqual(len(from_rows), 2)


if __name__ == "__main__":
    unittest.main()

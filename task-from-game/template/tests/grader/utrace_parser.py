"""Engine-independent Unreal Trace (.utrace) parser for Audio.SoundStart events.

Parses the Unreal Trace 2CRT v4.7 binary protocol across Unreal Engine 5.8.x
(5.8.2, 5.8.4, and source builds) with zero required third-party dependencies.
Uses optional ``lz4.block`` or system ``liblz4`` when available and falls back
to a built-in pure-Python LZ4 raw block decompressor.

Emits 7-field JSONL records:
  {"event", "asset", "sound_class", "game_tick", "trace_s", "device", "play_order"}
plus a summary line: "<N> game frames, <M> sound starts".
"""
from bisect import bisect_right
from collections import Counter, defaultdict
import ctypes
import json
import math
import os
from pathlib import Path
import struct
import sys

MAGIC = b"2CRT"
PROTOCOL_VERSION = b"\x04\x07"
_SKIP_CHANNELS = frozenset((0, 1, 16382, 16383))


def lz4_decompress_block_pure(src: bytes, out_len: int) -> bytes:
    """Pure-Python LZ4 raw block decompressor (zero external dependencies)."""
    if out_len < 0:
        raise ValueError(f"Invalid LZ4 output length: {out_len}")
    if out_len == 0 and not src:
        return b""
    out = bytearray()
    n = len(src)
    pos = 0
    while pos < n:
        token = src[pos]
        pos += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                if pos >= n:
                    raise ValueError("LZ4 truncated literal length")
                b = src[pos]
                pos += 1
                lit_len += b
                if b != 255:
                    break
        if pos + lit_len > n:
            raise ValueError("LZ4 truncated literals")
        out.extend(src[pos : pos + lit_len])
        pos += lit_len
        if pos >= n:
            break
        if pos + 2 > n:
            raise ValueError("LZ4 truncated match offset")
        offset = src[pos] | (src[pos + 1] << 8)
        pos += 2
        if offset == 0 or offset > len(out):
            raise ValueError(f"LZ4 invalid match offset {offset}")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                if pos >= n:
                    raise ValueError("LZ4 truncated match length")
                b = src[pos]
                pos += 1
                match_len += b
                if b != 255:
                    break
        start = len(out) - offset
        if match_len <= offset:
            out.extend(out[start : start + match_len])
        else:
            # Overlapping copy (RLE-style repeat)
            for i in range(match_len):
                out.append(out[start + i])
    if len(out) != out_len:
        raise ValueError(f"LZ4 output length {len(out)} != expected {out_len}")
    return bytes(out)


def _load_lz4_decompressor():
    """Return a fast LZ4 block decompressor (src, out_len) -> bytes, with pure-Python fallback."""
    try:
        import lz4.block as _lz4_block

        def _dec_pkg(src: bytes, out_len: int) -> bytes:
            out = _lz4_block.decompress(src, uncompressed_size=out_len)
            if len(out) != out_len:
                raise ValueError(f"LZ4 size mismatch: {len(out)} != {out_len}")
            return out

        return _dec_pkg
    except Exception:
        pass

    candidates = (
        ("lz4.dll", "liblz4.dll")
        if os.name == "nt"
        else ("/opt/homebrew/lib/liblz4.dylib", "liblz4.dylib", "liblz4.so.1", "liblz4.so")
    )
    for libname in candidates:
        try:
            lib = ctypes.CDLL(libname)
            fn = lib.LZ4_decompress_safe
            fn.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
            fn.restype = ctypes.c_int

            def _dec_c(src: bytes, out_len: int, _fn=fn) -> bytes:
                if out_len < 0:
                    raise ValueError(f"Invalid LZ4 output length: {out_len}")
                buf = ctypes.create_string_buffer(out_len)
                got = _fn(src, buf, len(src), out_len)
                if got != out_len:
                    raise ValueError(f"LZ4 decompress failed: {got} != {out_len}")
                return buf.raw

            return _dec_c
        except OSError:
            continue

    return lz4_decompress_block_pure


_DECOMPRESS_LZ4 = _load_lz4_decompressor()


def decompress_lz4_block(src: bytes, out_len: int) -> bytes:
    """Decompress a single raw LZ4 block using the active fast path or pure-Python fallback."""
    return _DECOMPRESS_LZ4(src, out_len)


def _word(buf: bytes, pos: int) -> int:
    return struct.unpack_from("<H", buf, pos)[0]


def split_packets(blob: bytes, check_time=None, decompress=None):
    """Split a 2CRT v4.7 Unreal trace binary into per-thread channel payloads."""
    if len(blob) < 8 or blob[:4] != MAGIC:
        raise ValueError("No valid Unreal trace header (expected 2CRT)")
    pos = 6 + _word(blob, 4)
    if pos + 2 > len(blob) or blob[pos : pos + 2] != PROTOCOL_VERSION:
        raise ValueError("Unsupported Unreal trace protocol version")
    pos += 2
    dec = decompress or _DECOMPRESS_LZ4
    out = defaultdict(bytearray)
    stats = Counter()
    pkt_count = 0
    while pos < len(blob):
        if check_time and (pkt_count & 255) == 0:
            check_time()
        pkt_count += 1
        if pos + 4 > len(blob):
            raise ValueError("Truncated trace packet header")
        sz, tag = struct.unpack_from("<HH", blob, pos)
        if sz < 4 or pos + sz > len(blob):
            raise ValueError(f"Invalid trace packet size {sz} at {pos}")
        data = blob[pos + 4 : pos + sz]
        pos += sz
        stats[tag >> 14] += 1
        if tag & 0x8000:
            if len(data) < 2:
                raise ValueError("Truncated LZ4 packet")
            uncompressed_len = _word(data, 0)
            data = dec(data[2:], uncompressed_len)
        out[tag & 0x3FFF].extend(data)
    return {k: bytes(v) for k, v in out.items()}, dict(stats)


def parse_schema(chan0: bytes):
    """Decode channel 0 event type definitions."""
    pos = 0
    types = {}
    while pos < len(chan0):
        if pos + 10 > len(chan0):
            raise ValueError("Truncated schema record")
        intro, n, tid, num, flags, ll, le = struct.unpack_from("<HHHBBBB", chan0, pos)
        if intro != 0 or tid in types or pos + 4 + n > len(chan0):
            raise ValueError(f"Malformed schema record tid={tid} at {pos}")
        off = pos + 10
        names = off + 8 * num
        cursor = names + ll + le
        if cursor > pos + 4 + n:
            raise ValueError(f"Truncated schema names for tid={tid}")
        code = (
            chan0[names : names + ll].decode("utf-8")
            + "."
            + chan0[names + ll : cursor].decode("utf-8")
        )
        fields = []
        for j in range(num):
            a, sub, offset, size, typ, length = struct.unpack_from("<BBHHBB", chan0, off + 8 * j)
            if cursor + length > pos + 4 + n:
                raise ValueError(f"Truncated schema field name for {code}")
            fields.append((chan0[cursor : cursor + length].decode("utf-8"), offset, size, typ, a, sub))
            cursor += length
        if not 0 <= pos + 4 + n - cursor <= 3:
            raise ValueError(f"Schema definition size mismatch for {code}")
        types[tid] = (code, flags, fields)
        pos += 4 + n
    return types


def extract_events(channels: dict, check_time=None):
    """Extract ($Trace.NewTrace, Misc.BeginFrame[game], Audio.SoundStart) from decoded channels."""
    if 0 not in channels:
        raise ValueError("Missing trace schema channel 0")
    ts = parse_schema(channels[0])

    def find_event(name, expected_flags, prefix):
        matches = [i for i, v in ts.items() if v[0] == name]
        if len(matches) != 1:
            raise ValueError(f"Expected unique schema event {name}, found {len(matches)}")
        tid = matches[0]
        _, actual_flags, fields = ts[tid]
        if actual_flags != expected_flags:
            raise ValueError(f"Unexpected flags for {name}: {actual_flags} != {expected_flags}")
        got_prefix = [(f[0], f[1], f[2], f[3]) for f in fields[: len(prefix)]]
        if got_prefix != prefix:
            raise ValueError(f"Unexpected field layout for {name}: {got_prefix} != {prefix}")
        return tid

    start_tid = find_event("$Trace.NewTrace", 4, [("StartCycle", 0, 8, 3), ("CycleFrequency", 8, 8, 3)])
    frame_tid = find_event("Misc.BeginFrame", 0, [("Cycle", 0, 8, 3), ("FrameType", 8, 1, 0)])
    audio_tid = find_event(
        "Audio.SoundStart",
        2,
        [
            ("DeviceId", 0, 4, 2),
            ("Timestamp", 4, 8, 3),
            ("PlayOrder", 12, 4, 2),
            ("AssetPath", 16, 0, 137),
            ("EventLogName", 16, 0, 137),
            ("SoundClassName", 16, 0, 137),
        ],
    )

    shapes = {}
    for tid, (name, flags, fields) in ts.items():
        length = 0
        for field_name, off, size, _kind, a, _sub in fields:
            if a != 0 or off != length:
                raise ValueError(f"Unsupported array/offset field {name}.{field_name}")
            length += size
        shapes[tid] = (length, not (flags & 4), bool(flags & 2), fields)

    # Validate channel 1 (important events) framing if present
    imp = channels.get(1, b"")
    p = 0
    while p < len(imp):
        if p + 4 > len(imp):
            raise ValueError("Truncated important-event header")
        tag, size = struct.unpack_from("<HH", imp, p)
        if tag in (frame_tid, audio_tid, start_tid):
            raise ValueError(f"Unexpected target event {tag} in channel 1")
        p += size + 4
    if p != len(imp):
        raise ValueError("Channel 1 framing mismatch")

    calls = []
    frames = []
    clocks = []
    ev_count = 0
    for tid, stream in channels.items():
        if tid in _SKIP_CHANNELS:
            continue
        p = 0
        slen = len(stream)
        while p < slen:
            if check_time and (ev_count & 4095) == 0:
                check_time()
            ev_count += 1
            b0 = stream[p]
            uid = b0 >> 1
            if b0 & 1:
                p += 1
                if p >= slen:
                    raise ValueError("Truncated extended event UID")
                uid += stream[p] << 7
            p += 1
            if uid in (4, 5):
                continue
            if uid in (8, 9):
                p += 7
                continue
            if uid not in shapes:
                raise ValueError(f"Unknown event uid={uid} in thread {tid} at {p}")
            fixed, serial, has_aux, fields = shapes[uid]
            if serial:
                p += 3
            at = p
            p += fixed
            if p > slen:
                raise ValueError(f"Truncated event payload uid={uid}")
            aux = {}
            if has_aux:
                prev_j = None
                while p < slen and stream[p] == 2:
                    if p + 4 > slen:
                        raise ValueError("Truncated aux header")
                    code = struct.unpack_from("<I", stream, p)[0] >> 8
                    j = code & 31
                    sz = code >> 5
                    p += 4
                    if j >= len(fields) or fields[j][2] != 0 or sz <= 0 or p + sz > slen:
                        raise ValueError(f"Malformed aux chunk uid={uid} field={j} sz={sz}")
                    if j in aux and j != prev_j:
                        raise ValueError(f"Non-contiguous aux field {j} in uid={uid}")
                    aux[j] = aux.get(j, b"") + stream[p : p + sz]
                    p += sz
                    prev_j = j
                if p >= slen or stream[p] != 6:
                    raise ValueError(f"Missing aux terminator for uid={uid}")
                p += 1
            if uid == audio_tid:
                device, t_cycle, play_order = struct.unpack_from("<IQI", stream, at)
                asset = aux.get(3, b"").decode("utf-16-le", errors="replace")
                sound_class = aux.get(5, b"").decode("utf-16-le", errors="replace")
                calls.append((t_cycle, device, play_order, asset, sound_class))
            elif uid == frame_tid and stream[at + 8] == 0:
                frames.append(struct.unpack_from("<Q", stream, at)[0])
            elif uid == start_tid:
                clocks.append(struct.unpack_from("<QQ", stream, at))
        if p != slen:
            raise ValueError(f"Thread {tid} stream overread")

    if len(clocks) != 1:
        raise ValueError(f"Expected 1 NewTrace clock record, got {len(clocks)}")
    epoch, hz = clocks[0]
    if hz <= 0 or not frames:
        raise ValueError("Invalid trace clock or zero game frames")
    frames.sort()
    calls.sort(key=lambda item: item[0])
    return frames, calls, (epoch, hz)


def parse_utrace_bytes(blob: bytes, check_time=None, decompress=None):
    """Parse raw .utrace bytes and return (rows, game_frame_count, summary_line)."""
    if check_time:
        check_time()
    channels, _ = split_packets(blob, check_time=check_time, decompress=decompress)
    frames, calls, (epoch, hz) = extract_events(channels, check_time=check_time)
    rows = []
    inv_hz = 1.0 / hz
    for cycle, device, play_order, asset, sound_class in calls:
        idx = bisect_right(frames, cycle) - 1
        trace_s = (cycle - epoch) * inv_hz
        if not math.isfinite(trace_s):
            raise ValueError("Non-finite trace_s")
        rows.append(
            {
                "event": "sound_start",
                "asset": asset,
                "sound_class": sound_class,
                "game_tick": idx if idx >= 0 else None,
                "trace_s": trace_s,
                "device": int(device),
                "play_order": int(play_order),
            }
        )
    summary = f"{len(frames)} game frames, {len(rows)} sound starts\n"
    return rows, len(frames), summary


def parse_utrace(trace_path, check_time=None, decompress=None):
    """Parse a .utrace file and return (rows, game_frame_count, summary_line)."""
    blob = Path(trace_path).read_bytes()
    return parse_utrace_bytes(blob, check_time=check_time, decompress=decompress)


def format_jsonl(rows) -> str:
    """Serialize Audio.SoundStart rows to compact 7-field JSONL."""
    return "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        for row in rows
    )


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        sys.stderr.write("usage: utrace_parser.py FILE.utrace\n")
        return 2
    try:
        rows, _, summary = parse_utrace(args[0])
    except Exception as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    out = sys.stdout
    out.write(format_jsonl(rows))
    out.flush()
    sys.stderr.write(summary)
    sys.stderr.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

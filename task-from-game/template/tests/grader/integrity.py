"""Protected-file SHA-256 digest helpers for T3 maintenance tasks.

Generates and verifies ``start_digest.json`` (CRLF-normalized text digests for
source/config trees) and ``measuring_digest.json`` (exact binary SHA-256
digests for test harnesses, maps, and locked data files/CSV columns).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

DEFAULT_SOURCE_DIRS = ("Source", "Config", "Content/Data")
DEFAULT_TEXT_SUFFIXES = frozenset(
    (
        ".h",
        ".hpp",
        ".cpp",
        ".cc",
        ".c",
        ".inl",
        ".cs",
        ".ini",
        ".cfg",
        ".csv",
        ".tsv",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
        ".py",
        ".sh",
        ".bat",
        ".ps1",
        ".txt",
        ".md",
        ".uproject",
        ".uplugin",
        ".usf",
        ".ush",
        ".hlsl",
    )
)


def sha256_bytes(data: bytes) -> str:
    """Return lowercase hexadecimal SHA-256 digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(
    path: str | Path,
    *,
    normalize_text: bool = False,
    text_suffixes=DEFAULT_TEXT_SUFFIXES,
) -> str:
    """Compute SHA-256 of a file, optionally normalizing CRLF to LF for text suffixes."""
    p = Path(path)
    data = p.read_bytes()
    if normalize_text and p.suffix.lower() in text_suffixes:
        data = data.replace(b"\r\n", b"\n")
    return sha256_bytes(data)


def value_digest(value: object) -> str:
    """Compute a deterministic SHA-256 digest of a JSON-serializable value."""
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return sha256_bytes(encoded)


def file_digests(
    root: str | Path,
    files=(),
    directories=(),
    *,
    normalize_text: bool = False,
    text_suffixes=DEFAULT_TEXT_SUFFIXES,
) -> dict[str, str]:
    """Hash explicit files and all files recursively under directories relative to root."""
    root_path = Path(root).resolve()
    candidates: set[Path] = set()
    for rel in files:
        target = (root_path / rel).resolve()
        if not target.is_relative_to(root_path):
            raise ValueError(f"Path escapes project root: {rel}")
        candidates.add(target)
    for rel in directories:
        base = (root_path / rel).resolve()
        if not base.is_relative_to(root_path):
            raise ValueError(f"Directory escapes project root: {rel}")
        if base.is_dir():
            for child in base.rglob("*"):
                if child.is_file() and not child.is_symlink() and child.resolve().is_relative_to(root_path):
                    candidates.add(child.resolve())

    digests: dict[str, str] = {}
    for path in sorted(candidates):
        if path.is_file():
            rel_key = path.relative_to(root_path).as_posix()
            digests[rel_key] = sha256_file(path, normalize_text=normalize_text, text_suffixes=text_suffixes)
    return digests


def csv_rows(path: str | Path):
    """Yield stripped non-empty, non-comment CSV rows from a UTF-8 (optional BOM) file."""
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if line and not line.startswith("#"):
                yield [cell.strip() for cell in next(csv.reader([line], skipinitialspace=True, strict=True))]


def protected_csv_columns(
    path: str | Path,
    columns: list[str] | tuple[str, ...],
    *,
    unique_key_column: str | None = None,
) -> list[list[str]]:
    """Extract a canonical sorted projection of locked CSV columns."""
    rows = csv_rows(path)
    header = next(rows, [])
    if not header:
        raise ValueError("Empty CSV file")
    if len({col.lower() for col in header}) != len(header):
        raise ValueError("Duplicate columns in CSV header")
    indices = [header.index(col) for col in columns]
    key_idx = header.index(unique_key_column) if unique_key_column is not None else None
    seen_keys: set[str] = set()
    projected: list[list[str]] = []
    for row in rows:
        if key_idx is not None:
            k = row[key_idx].lower()
            if k in seen_keys:
                raise ValueError(f"Duplicate key '{row[key_idx]}' in CSV")
            seen_keys.add(k)
        projected.append([row[i] for i in indices])
    return sorted(projected)


def protected_kv_csv(path: str | Path, keys: list[str] | tuple[str, ...]) -> dict[str, str]:
    """Extract a canonical dict of locked key-value entries from a two-column CSV file."""
    wanted = {k.lower() for k in keys}
    found: dict[str, str] = {}
    for row in csv_rows(path):
        if len(row) < 2:
            continue
        key = row[0].lower()
        if key in wanted:
            if key in found:
                raise ValueError(f"Duplicate protected key '{key}' in CSV")
            found[key] = row[1]
    return found


def build_start_digest(
    root: str | Path,
    *,
    directories=DEFAULT_SOURCE_DIRS,
    files=(),
    normalize_text: bool = True,
) -> dict[str, object]:
    """Build a start_digest.json payload (CRLF-normalized text digests by default)."""
    dir_list = [Path(d).as_posix() for d in directories]
    return {
        "normalize_text": bool(normalize_text),
        "directories": dir_list,
        "files": file_digests(root, files, dir_list, normalize_text=normalize_text),
    }


def build_measuring_digest(
    root: str | Path,
    *,
    files=(),
    directories=(),
    normalize_text: bool = False,
    locked_tables: dict[str, dict[str, object]] | None = None,
    locked_kv: dict[str, list[str] | tuple[str, ...]] | None = None,
) -> dict[str, object]:
    """Build a measuring_digest.json payload for byte-level protection of test harnesses and locked data."""
    root_path = Path(root).resolve()
    file_list = [Path(f).as_posix() for f in files]
    dir_list = [Path(d).as_posix() for d in directories]
    digests = file_digests(root_path, file_list, dir_list, normalize_text=normalize_text)
    missing = sorted(set(file_list) - digests.keys())
    if missing:
        raise FileNotFoundError(f"Missing measuring files: {missing}")

    payload: dict[str, object] = {
        "normalize_text": bool(normalize_text),
        "directories": dir_list,
        "files": digests,
    }
    if locked_tables:
        table_specs: dict[str, dict[str, object]] = {}
        for rel, spec in sorted(locked_tables.items()):
            rel_posix = Path(rel).as_posix()
            cols = list(spec["columns"])
            key_col = spec.get("unique_key_column")
            proj = protected_csv_columns(root_path / rel_posix, cols, unique_key_column=key_col)
            entry: dict[str, object] = {"columns": cols, "sha256": value_digest(proj)}
            if key_col is not None:
                entry["unique_key_column"] = key_col
            table_specs[rel_posix] = entry
        payload["locked_tables"] = table_specs

    if locked_kv:
        kv_specs: dict[str, dict[str, object]] = {}
        for rel, keys in sorted(locked_kv.items()):
            rel_posix = Path(rel).as_posix()
            key_list = list(keys)
            kv = protected_kv_csv(root_path / rel_posix, key_list)
            kv_specs[rel_posix] = {"keys": key_list, "sha256": value_digest(kv)}
        payload["locked_kv"] = kv_specs

    return payload


def verify_digests(
    root: str | Path,
    expected: dict[str, object],
    *,
    normalize_text: bool | None = None,
) -> dict[str, object]:
    """Verify a project root against a start_digest or measuring_digest manifest.

    Accepts both structured manifests (``{"files": {...}, "directories": [...], ...}``)
    and flat ``{rel_path: sha256}`` mappings.
    """
    root_path = Path(root).resolve()
    if "files" in expected and isinstance(expected["files"], dict):
        want_files: dict[str, str] = {str(k): str(v) for k, v in expected["files"].items()}
        directories = list(expected.get("directories", ()))
        norm = bool(expected.get("normalize_text", False)) if normalize_text is None else bool(normalize_text)
        locked_tables = expected.get("locked_tables") or {}
        locked_kv = expected.get("locked_kv") or {}
    else:
        want_files = {str(k): str(v) for k, v in expected.items()}
        directories = []
        norm = False if normalize_text is None else bool(normalize_text)
        locked_tables = {}
        locked_kv = {}

    have_files = file_digests(root_path, want_files.keys(), directories, normalize_text=norm)
    missing = sorted(p for p in want_files if p not in have_files)
    extra = sorted(p for p in have_files if p not in want_files)
    modified = sorted(p for p in want_files.keys() & have_files.keys() if have_files[p] != want_files[p])

    table_changes: list[str] = []
    for rel, spec in sorted(locked_tables.items()):
        try:
            proj = protected_csv_columns(
                root_path / rel,
                spec["columns"],
                unique_key_column=spec.get("unique_key_column"),
            )
            if value_digest(proj) != spec["sha256"]:
                table_changes.append(rel)
        except (OSError, UnicodeError, ValueError, IndexError, KeyError, csv.Error):
            table_changes.append(rel)

    for rel, spec in sorted(locked_kv.items()):
        try:
            kv = protected_kv_csv(root_path / rel, spec["keys"])
            if value_digest(kv) != spec["sha256"]:
                table_changes.append(rel)
        except (OSError, UnicodeError, ValueError, IndexError, KeyError, csv.Error):
            table_changes.append(rel)

    table_changes = sorted(set(table_changes))
    changed = sorted(set(missing) | set(extra) | set(modified) | set(table_changes))
    return {
        "ok": not changed,
        "missing": missing,
        "extra": extra,
        "modified": modified,
        "table_changes": table_changes,
        "changed": changed,
    }


def write_digest_file(path: str | Path, payload: dict[str, object]) -> None:
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def load_digest_file(path: str | Path) -> dict[str, object]:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate or verify T3 protected-file SHA-256 digests.")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Generate a start_digest.json or measuring_digest.json manifest")
    gen.add_argument("--project", required=True, type=Path, help="Project root directory")
    gen.add_argument("--out", required=True, type=Path, help="Output JSON path")
    gen.add_argument("--files", nargs="*", default=(), help="Explicit relative file paths to hash")
    gen.add_argument("--dirs", nargs="*", default=(), help="Relative directories to hash recursively")
    gen.add_argument("--normalize-text", action="store_true", help="Normalize CRLF to LF for text suffixes")

    ver = sub.add_parser("verify", help="Verify a project directory against a digest JSON manifest")
    ver.add_argument("--project", required=True, type=Path, help="Project root directory")
    ver.add_argument("--digest", required=True, type=Path, help="Digest JSON file path")
    ver.add_argument("--json", dest="as_json", action="store_true", help="Output JSON result")

    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            payload = build_measuring_digest(
                args.project,
                files=args.files,
                directories=args.dirs,
                normalize_text=args.normalize_text,
            )
            write_digest_file(args.out, payload)
            return 0
        result = verify_digests(args.project, load_digest_file(args.digest))
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"Integrity error: {exc}\n")
        return 2

    if args.as_json:
        sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    else:
        status = "OK" if result["ok"] else f"CHANGED ({len(result['changed'])} file(s))"
        sys.stdout.write(f"Integrity check: {status}\n")
        for item in result["changed"]:
            sys.stdout.write(f"  - {item}\n")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

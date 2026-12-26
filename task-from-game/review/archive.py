"""Verify the kit export without sending it anywhere."""

import zipfile
from pathlib import PurePosixPath

from records import require


def inspect_zip(path, slug, package):
    require(path.stat().st_size <= 10 << 30, "oversize ZIP")
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        require(
            len(set(names)) == len(names)
            and names
            and sum(i.file_size for i in archive.infolist()) <= 10 << 30,
            "invalid ZIP inventory",
        )
        for name in names:
            parts = PurePosixPath(name).parts
            require(
                parts
                and parts[0] == slug
                and ".." not in parts
                and "\\" not in name
                and (
                    len(parts) == 1
                    or parts[1]
                    in (
                        "task.toml",
                        "instruction.md",
                        "GDD.md",
                        "environment",
                        "solution",
                        "tests",
                        "evidence",
                    )
                ),
                "unexpected ZIP entry",
            )
        for rel in ("instruction.md", "tests/rubric.json"):
            require(
                archive.read(slug + "/" + rel) == (package / rel).read_bytes(),
                f"export changed {rel}",
            )
        require(archive.testzip() is None, "ZIP integrity failed")

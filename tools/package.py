#!/usr/bin/env python3
"""Make a source-only archive with stable ordering, timestamps and modes."""
import gzip
import hashlib
import io
from pathlib import Path
import re
import tarfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()
if not re.fullmatch(r"\d+\.\d+\.\d+", VERSION):
    raise ValueError("invalid VERSION")
NAME = f"edgeweave-{VERSION}"
ARCHIVE = ROOT / "dist" / f"{NAME}-source.tar.gz"


def source_paths():
    paths = [ROOT / part for part in ("Makefile", "VERSION", ".gitignore", "README.md")]
    for folder, extensions in {
        "src": (".cpp", ".hpp"), "examples": (".ew", ".csv", ".hex", ".asm"),
        "tools": (".py",), "tests": (".py",), "docs": (".md", ".svg", ".csv"),
    }.items():
        paths.extend(p for p in (ROOT / folder).rglob("*") if p.suffix in extensions)
    for path in sorted(paths):
        if path.is_symlink() or not path.is_file() or ROOT not in path.resolve().parents:
            raise ValueError(f"unexpected source path {path}")
        yield path


def main():
    archive = io.BytesIO()
    with gzip.GzipFile(fileobj=archive, mode="wb", mtime=0, filename="") as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for path in source_paths():
                data = path.read_bytes()
                entry = tarfile.TarInfo(f"{NAME}/{path.relative_to(ROOT).as_posix()}")
                entry.size, entry.mode = len(data), 0o644
                tar.addfile(entry, io.BytesIO(data))
    data = archive.getvalue()
    ARCHIVE.parent.mkdir(exist_ok=True)
    ARCHIVE.write_bytes(data)
    print(f"{hashlib.sha256(data).hexdigest()}  {ARCHIVE.relative_to(ROOT)} ({len(data):,} bytes)")


if __name__ == "__main__":
    main()

"""
Turns an upload into a flat list of (path, read) entries, whether the engineer sent the
diagnostic package as a zip or as the already-unzipped folder. The analyzers only see
PackageFile objects, so they never need to know which one it was.
"""

import zipfile
from dataclasses import dataclass
from typing import BinaryIO, Callable, List, Sequence

# Refuse uploads that would unzip to more than this. A zip is tiny on the wire but can
# expand massively (a "zip bomb"), and we read every file into memory line by line.
MAX_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024

# First path segments the diagnostic package uses (see diagnostics/service.py and each
# collector). Used to tell the real package root apart from a wrapper folder.
KNOWN_ROOTS = {
    "manifest.json",
    "logs",
    "axone",
    "cms",
    "core-dumps",
    "firewall",
    "netshoot",
    "prometheus",
    "umf_rti",
}

# OS clutter that ends up in hand-made zips and folders; never worth reporting as skipped
JUNK_SEGMENTS = {"__MACOSX", ".DS_Store", "Thumbs.db", "desktop.ini"}


class InvalidLogArchiveError(Exception):
    """Raised when the upload is not a package we can analyze."""

    pass


@dataclass
class PackageFile:
    # Path inside the package, "/"-separated, with any wrapper folder removed
    path: str
    size: int
    read: Callable[[], bytes]

    def read_text(self) -> str:
        # errors="replace" so one bad byte in a binary-ish log doesn't drop the whole file
        return self.read().decode("utf-8", errors="replace")


def _clean(path: str) -> str:
    return path.replace("\\", "/").lstrip("/")


def _is_junk(path: str) -> bool:
    return any(part in JUNK_SEGMENTS for part in path.split("/"))


def strip_wrapper_folders(paths: Sequence[str]) -> int:
    """
    Returns how many leading folders every path shares that are not part of the package.

    Picking the unzipped folder in a browser gives "diagnostics-2026-11-15/axone/...", and
    re-zipping that folder by hand does the same. We strip shared leading folders until a
    known package root (logs/, axone/, manifest.json, ...) shows up.
    """
    split = [p.split("/") for p in paths]
    depth = 0
    while split and all(len(parts) > depth + 1 for parts in split):
        segment = split[0][depth]
        if segment in KNOWN_ROOTS or any(parts[depth] != segment for parts in split):
            break
        depth += 1
    return depth


def _finish(files: List[PackageFile]) -> List[PackageFile]:
    files = [f for f in files if not _is_junk(f.path)]
    if sum(f.size for f in files) > MAX_UNCOMPRESSED_BYTES:
        raise InvalidLogArchiveError(
            f"Package is larger than {MAX_UNCOMPRESSED_BYTES // (1024 * 1024)} MB"
        )
    depth = strip_wrapper_folders([f.path for f in files])
    for f in files:
        f.path = "/".join(f.path.split("/")[depth:])
    return files


def files_from_zip(file: BinaryIO) -> List[PackageFile]:
    """Lists the files in an uploaded zip. The caller must keep `file` open while reading."""
    try:
        zf = zipfile.ZipFile(file)
    except zipfile.BadZipFile as e:
        raise InvalidLogArchiveError("File is not a valid zip archive") from e

    def reader(info: zipfile.ZipInfo) -> Callable[[], bytes]:
        return lambda: zf.read(info)

    return _finish(
        [
            PackageFile(path=_clean(info.filename), size=info.file_size, read=reader(info))
            for info in zf.infolist()
            if not info.is_dir()
        ]
    )


def files_from_folder(uploads: Sequence[tuple]) -> List[PackageFile]:
    """
    Builds the file list from a folder upload: (relative_path, binary file, size) per file.
    The browser sends each file's path inside the picked folder (webkitRelativePath).
    """
    if not uploads:
        raise InvalidLogArchiveError("The folder is empty")

    def reader(handle: BinaryIO) -> Callable[[], bytes]:
        def read() -> bytes:
            handle.seek(0)
            return handle.read()

        return read

    return _finish(
        [
            PackageFile(path=_clean(path), size=size, read=reader(handle))
            for path, handle, size in uploads
            if _clean(path)
        ]
    )

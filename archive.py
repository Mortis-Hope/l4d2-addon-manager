"""Unified access to addon containers: VPK archives and ZIP files in disguise."""
from __future__ import annotations

import io
import os
import zipfile

from vpk import VPK, VPKError


class ZipEntry:
    """A member of a ZIP archive, shaped like :class:`vpk.Entry`."""

    __slots__ = ("path", "size", "_info")

    def __init__(self, info: zipfile.ZipInfo) -> None:
        self.path = info.filename.replace("\\", "/")
        self.size = info.file_size
        self._info = info

    @property
    def ext(self) -> str:
        return self.path.rsplit(".", 1)[-1].lower() if "." in self.path else ""

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ZipEntry {self.path!r} {self.size}B>"


class ZipArchive:
    """Read-only view over a ZIP container (some addons ship as plain zip)."""

    def __init__(self, path: str) -> None:
        self.path = os.path.abspath(path)
        self.format = "zip"
        self.version = 0
        self._zip = zipfile.ZipFile(self.path)
        self.entries = []
        seen: dict[str, ZipEntry] = {}
        for info in self._zip.infolist():
            if info.is_dir():
                continue
            entry = ZipEntry(info)
            self.entries.append(entry)
            seen[entry.path.lower()] = entry
        self._by_path = seen

    def find(self, *candidates: str):
        for cand in candidates:
            hit = self._by_path.get(cand.lower())
            if hit is not None:
                return hit
        return None

    def find_suffix(self, suffix: str):
        suffix = suffix.lower()
        for entry in self.entries:
            if entry.path.lower().endswith(suffix):
                return entry
        return None

    def exists(self, path: str) -> bool:
        return path.lower() in self._by_path

    def read(self, entry: ZipEntry) -> bytes:
        return self._zip.read(entry._info)

    def close(self) -> None:
        self._zip.close()


def sniff(path: str) -> str:
    """Return 'vpk', 'zip' or 'unknown' by looking at the magic bytes."""
    with open(path, "rb") as fp:
        head = fp.read(4)
    if head[:4] == b"PK\x03\x04":
        return "zip"
    if head[:4] == b"\x34\x12\xaa\x55":
        return "vpk"
    return "unknown"


def open_archive(path: str):
    """Open a VPK or ZIP addon container, raising VPKError when unsupported."""
    kind = sniff(path)
    if kind == "zip":
        return ZipArchive(path)
    if kind == "vpk":
        return VPK(path)
    raise VPKError("unknown container format (not VPK or ZIP)")

"""Dependency-free reader for Valve Pak (VPK) archives.

Supports the legacy 12-byte header (VPK v1) and the 28-byte header (VPK v2),
multi-chunk archives and preload data.  Only the directory tree is parsed
eagerly; file payloads are read on demand.
"""
from __future__ import annotations

import os
import struct

VPK_SIGNATURE = 0x55AA1234
DIR_VPK_INDEX = 0x7FFF


class VPKError(Exception):
    """Raised when a file is not a readable VPK archive."""


class Entry:
    """One file record inside a VPK directory tree."""

    __slots__ = ("path", "crc", "preload", "archive", "offset", "length", "preload_data")

    def __init__(self, path, crc, preload, archive, offset, length, preload_data):
        self.path = path
        self.crc = crc
        self.preload = preload
        self.archive = archive
        self.offset = offset
        self.length = length
        self.preload_data = preload_data

    @property
    def ext(self) -> str:
        return self.path.rsplit(".", 1)[-1].lower() if "." in self.path else ""

    @property
    def size(self) -> int:
        return self.preload + self.length

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<Entry {self.path!r} {self.size}B>"


class _Cursor:
    """Bounds-checked string/integer reader over the in-memory tree block."""

    __slots__ = ("buf", "pos")

    def __init__(self, buf: bytes) -> None:
        self.buf = buf
        self.pos = 0

    def cstr(self) -> str:
        end = self.buf.find(b"\x00", self.pos)
        if end < 0:
            raise VPKError("unterminated string in directory tree")
        raw = self.buf[self.pos:end]
        self.pos = end + 1
        return raw.decode("utf-8", "replace")

    def unpack(self, fmt: str, n: int):
        if self.pos + n > len(self.buf):
            raise VPKError("truncated directory entry")
        values = struct.unpack_from(fmt, self.buf, self.pos)
        self.pos += n
        return values

    def take(self, n: int) -> bytes:
        if n <= 0:
            return b""
        if self.pos + n > len(self.buf):
            raise VPKError("truncated preload data")
        out = self.buf[self.pos:self.pos + n]
        self.pos += n
        return out


class VPK:
    """Read a VPK archive's directory tree and extract single files."""

    def __init__(self, path: str) -> None:
        self.path = os.path.abspath(path)
        self.version = 0
        self.header_size = 0
        self.tree_size = 0
        self.data_offset = 0
        self.entries: list[Entry] = []
        self._by_path: dict[str, Entry] = {}
        self._load()

    # -- parsing ---------------------------------------------------------
    def _load(self) -> None:
        size = os.path.getsize(self.path)
        with open(self.path, "rb") as fp:
            head = fp.read(28)
        if len(head) < 12:
            raise VPKError("file is too small to be a VPK")
        sig, ver = struct.unpack_from("<II", head, 0)
        if sig != VPK_SIGNATURE:
            raise VPKError("bad VPK signature")
        if ver == 1:
            tree_size = struct.unpack_from("<I", head, 8)[0]
            self.header_size = 12
        elif ver == 2:
            if len(head) < 28:
                raise VPKError("truncated VPK v2 header")
            tree_size = struct.unpack_from("<I", head, 8)[0]
            self.header_size = 28
        else:
            raise VPKError(f"unsupported VPK version {ver}")
        if tree_size > size or self.header_size + tree_size > size:
            raise VPKError("directory tree size exceeds file size")
        self.version = ver
        self.tree_size = tree_size
        self.data_offset = self.header_size + tree_size

        with open(self.path, "rb") as fp:
            fp.seek(self.header_size)
            tree = fp.read(tree_size)
        self.entries = self._parse_tree(tree)
        self._by_path = {e.path.lower(): e for e in self.entries}

    @staticmethod
    def _parse_tree(tree: bytes) -> list[Entry]:
        entries: list[Entry] = []
        cur = _Cursor(tree)
        while True:
            ext = cur.cstr()
            if not ext:
                break
            while True:
                path = cur.cstr()
                if not path:
                    break
                # Valve writes a single space for the archive root.
                path = path.strip().replace("\\", "/").strip("/")
                while True:
                    name = cur.cstr()
                    if not name:
                        break
                    crc, preload, archive, offset, length, term = cur.unpack("<IHHIIH", 18)
                    if term != 0xFFFF:
                        raise VPKError("malformed directory entry")
                    pdata = cur.take(preload)
                    full = f"{path}/{name}.{ext}" if path else f"{name}.{ext}"
                    entries.append(Entry(full, crc, preload, archive, offset, length, pdata))
        return entries

    # -- access ----------------------------------------------------------
    def find(self, *candidates: str) -> Entry | None:
        for cand in candidates:
            hit = self._by_path.get(cand.lower())
            if hit is not None:
                return hit
        return None

    def find_suffix(self, suffix: str) -> Entry | None:
        suffix = suffix.lower()
        for entry in self.entries:
            if entry.path.lower().endswith(suffix):
                return entry
        return None

    def exists(self, path: str) -> bool:
        return path.lower() in self._by_path

    def read(self, entry: Entry) -> bytes:
        payload = b""
        if entry.length:
            if entry.archive == DIR_VPK_INDEX:
                with open(self.path, "rb") as fp:
                    fp.seek(self.data_offset + entry.offset)
                    payload = fp.read(entry.length)
            else:
                with open(self._chunk_path(entry.archive), "rb") as fp:
                    fp.seek(entry.offset)
                    payload = fp.read(entry.length)
        if entry.preload:
            payload = entry.preload_data + payload
        return payload

    def _chunk_path(self, index: int) -> str:
        base = self.path[:-4] if self.path.lower().endswith(".vpk") else self.path
        if base.lower().endswith("_dir"):
            base = base[:-4]
        return f"{base}_{index:03d}.vpk"


def read_entry_text(vpk, entry) -> str:
    """Decode a text entry, tolerating UTF-8 / UTF-16 / GBK payloads."""
    raw = vpk.read(entry)
    text = None
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
    elif raw.count(b"\x00") > max(8, len(raw[:400]) // 4):
        text = raw.decode("utf-16-le", "replace")
    if text is None:
        for enc in ("utf-8-sig", "gbk", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:  # pragma: no cover - latin-1 never fails
            text = raw.decode("latin-1", "replace")
    return text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")

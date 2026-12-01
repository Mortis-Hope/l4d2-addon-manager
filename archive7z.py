"""7z support through the bsdtar/libarchive binary shipped with Windows.

Windows 10 (1803+) and Windows 11 include `%SystemRoot%\\System32\\tar.exe`,
which is bsdtar linked against libarchive and can *read* 7z archives.  That
keeps the manager dependency-free: no py7zr, no bundled 7-Zip.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile


class SevenZipError(Exception):
    """Raised when the archive cannot be listed or extracted."""


def tar_exe() -> str | None:
    candidate = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                             "System32", "tar.exe")
    if os.path.isfile(candidate):
        return candidate
    return shutil.which("tar") or shutil.which("bsdtar")


def available() -> bool:
    return tar_exe() is not None


def _decode(raw: bytes) -> str:
    """bsdtar emits file names in the console code page (GBK on zh-CN)."""
    for encoding in ("utf-8-sig", "gbk", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "replace")


class _Entry:
    __slots__ = ("path",)

    def __init__(self, path: str) -> None:
        self.path = path

    def __repr__(self) -> str:  # pragma: no cover
        return f"<7z {self.path!r}>"


class SevenZipArchive:
    """Read-only view over a 7z archive, shaped like `archive.ZipArchive`."""

    def __init__(self, path: str) -> None:
        self.path = os.path.abspath(path)
        self._tar = tar_exe()
        if not self._tar:
            raise SevenZipError("系统里找不到 tar.exe（Windows 10 1803+ 自带），无法读取 7z")
        self.names = self._list()
        self.entries = [_Entry(name.rstrip("/")) for name in self.names
                        if not name.endswith("/")]

    # -- listing ---------------------------------------------------------
    def _list(self) -> list[str]:
        result = subprocess.run([self._tar, "-tf", self.path],
                                capture_output=True, timeout=300)
        if result.returncode != 0:
            detail = _decode(result.stderr).strip()[:200]
            raise SevenZipError(f"无法读取 7z：{detail or 'tar 返回错误'}")
        names = []
        for line in _decode(result.stdout).splitlines():
            line = line.strip().replace("\\", "/")
            if line:
                names.append(line)
        return names

    # -- reading ---------------------------------------------------------
    def read(self, member: str) -> bytes:
        result = subprocess.run([self._tar, "-xOf", self.path, member],
                                capture_output=True, timeout=300)
        if result.returncode != 0:
            detail = _decode(result.stderr).strip()[:200]
            raise SevenZipError(f"解压失败（{member}）：{detail}")
        return result.stdout

    def extract(self, member: str, dest: str) -> None:
        """Stream one member into `dest` without buffering it in memory."""
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        tmp = dest + ".part"
        with open(tmp, "wb") as fp:
            result = subprocess.run([self._tar, "-xOf", self.path, member],
                                    stdout=fp, stderr=subprocess.PIPE, timeout=600)
        if result.returncode != 0:
            try:
                os.remove(tmp)
            except OSError:
                pass
            detail = _decode(result.stderr).strip()[:200]
            raise SevenZipError(f"解压失败（{member}）：{detail}")
        os.replace(tmp, dest)

    def extract_tree(self, prefix: str, dest: str) -> int:
        """Extract every member under `prefix`, stripping it, into `dest`."""
        prefix = prefix.replace("\\", "/")
        members = [name for name in self.names
                   if not name.endswith("/") and (not prefix or name.startswith(prefix))]
        if not members:
            raise SevenZipError("压缩包里没有匹配的文件")

        os.makedirs(dest, exist_ok=True)
        written = 0
        with tempfile.TemporaryDirectory(prefix="l4d2_7z_") as tmp:
            for start in range(0, len(members), 40):
                chunk = members[start:start + 40]
                result = subprocess.run(
                    [self._tar, "-xf", self.path, "-C", tmp, *chunk],
                    capture_output=True, timeout=600)
                if result.returncode != 0:
                    detail = _decode(result.stderr).strip()[:200]
                    raise SevenZipError(f"解压失败：{detail}")
            for member in members:
                source = os.path.join(tmp, *member.split("/"))
                if not os.path.isfile(source):
                    continue
                relative = member[len(prefix):] if prefix else member
                relative = relative.lstrip("/")
                if not relative or relative.startswith("..") or ":" in relative:
                    continue
                target = os.path.join(dest, *relative.split("/"))
                if not os.path.abspath(target).startswith(os.path.abspath(dest) + os.sep):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.move(source, target)
                written += 1
        if not written:
            raise SevenZipError("压缩包结构无法识别")
        return written

    def close(self) -> None:
        """Interface parity with ZipArchive."""

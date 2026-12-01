"""Read and update the game's own `addonlist.txt` (enable/disable state).

L4D2 stores the state bit for every mounted addon in
`<game>/left4dead2/addonlist.txt`, which is ANSI (GBK on Chinese Windows)
encoded.  Editing that file is exactly what the in-game addon manager does,
so it is safer than renaming or moving VPKs.
"""
from __future__ import annotations

import os
import re
import shutil
import time

_ENTRY_RE = re.compile(r'^(\s*)"((?:[^"\\]|\\.)*)"(\s*)"((?:[^"\\]|\\.)*)"(\s*(?://.*)?)$')


class AddonListError(Exception):
    pass


class AddonList:
    """Parsed view of addonlist.txt that can be rewritten in place."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.encoding = "gbk"
        self.newline = "\r\n"
        self.exists = os.path.isfile(path)
        self.lines: list[str] = []
        self.values: dict[str, str] = {}
        self._line_of: dict[str, int] = {}
        self._load()

    # -- io --------------------------------------------------------------
    def _detect_encoding(self, raw: bytes) -> str:
        if raw.startswith(b"\xef\xbb\xbf"):
            return "utf-8-sig"
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return "gbk"
        # Pure-ASCII files are byte-identical in both encodings, but the game
        # writes ANSI (GBK) and expects to read it back, so stay on GBK.
        return "utf-8" if any(ord(ch) > 127 for ch in text) else "gbk"

    def _load(self) -> None:
        if not self.exists:
            self.lines = ['"AddonList"', "{", "}", ""]
            self.newline = "\r\n"
            return
        try:
            with open(self.path, "rb") as fp:
                raw = fp.read()
        except OSError as exc:
            raise AddonListError(f"无法读取 addonlist.txt: {exc}") from exc
        self.encoding = self._detect_encoding(raw)
        text = raw.decode(self.encoding, "replace")
        if "\r\n" in text:
            self.newline = "\r\n"
        elif "\n" in text:
            self.newline = "\n"
        self.lines = text.splitlines(keepends=True)
        if self.lines and not self.lines[-1].endswith(("\n", "\r")):
            self.lines[-1] += self.newline
        for idx, line in enumerate(self.lines):
            body = line.rstrip("\r\n")
            match = _ENTRY_RE.match(body)
            if not match:
                continue
            key = match.group(2).replace("\\\\", "\\")
            self.values[key.lower()] = match.group(4)
            self._line_of[key.lower()] = idx

    # -- queries ---------------------------------------------------------
    @staticmethod
    def canon(rel: str) -> str:
        """Canonical key as used by the game: backslashes, no leading slash."""
        return rel.replace("/", "\\").lstrip("\\")

    def state_of(self, rel: str) -> str | None:
        return self.values.get(self.canon(rel).lower())

    def enabled_count(self) -> int:
        return sum(1 for v in self.values.values() if v.strip() == "1")

    # -- mutation --------------------------------------------------------
    def set_many(self, rels: list[str], enabled: bool) -> int:
        """Set the flag for several addons; returns number of changed entries."""
        changed = 0
        value = "1" if enabled else "0"
        for rel in rels:
            key = self.canon(rel)
            low = key.lower()
            if low in self.values and self.values[low] == value:
                continue
            if low in self._line_of:
                idx = self._line_of[low]
                body = self.lines[idx].rstrip("\r\n")
                match = _ENTRY_RE.match(body)
                if not match:
                    continue
                new_body = f'{match.group(1)}"{match.group(2)}"{match.group(3)}"{value}"{match.group(5)}'
                self.lines[idx] = new_body + self.newline
                self.values[low] = value
                changed += 1
            else:
                self._append(key, value)
                changed += 1
        return changed

    def _append(self, key: str, value: str) -> None:
        insert_at = len(self.lines)
        for idx in range(len(self.lines) - 1, -1, -1):
            if self.lines[idx].strip().startswith("}"):
                insert_at = idx
                break
        self.lines.insert(insert_at, f'\t"{key}"\t\t"{value}"{self.newline}')
        self.values[key.lower()] = value
        # indices after the insertion point shift by one
        for k, idx in list(self._line_of.items()):
            if idx >= insert_at:
                self._line_of[k] = idx + 1
        self._line_of[key.lower()] = insert_at

    def remove(self, rels: list[str]) -> int:
        victims = {self.canon(r).lower() for r in rels}
        if not victims:
            return 0
        kept: list[str] = []
        removed = 0
        for line in self.lines:
            match = _ENTRY_RE.match(line.rstrip("\r\n"))
            if match and match.group(2).replace("\\\\", "\\").lower() in victims:
                removed += 1
                continue
            kept.append(line)
        self.lines = kept
        self._load_from_lines()
        return removed

    def update_key(self, old_rel: str, new_rel: str) -> bool:
        key = self.canon(old_rel)
        low = key.lower()
        if low not in self._line_of:
            return False
        idx = self._line_of[low]
        match = _ENTRY_RE.match(self.lines[idx].rstrip("\r\n"))
        if not match:
            return False
        value = match.group(4)
        self.lines[idx] = (f'{match.group(1)}"{self.canon(new_rel)}"{match.group(3)}'
                           f'"{value}"{match.group(5)}{self.newline}')
        self._load_from_lines()
        return True

    def _load_from_lines(self) -> None:
        self.values.clear()
        self._line_of.clear()
        for idx, line in enumerate(self.lines):
            match = _ENTRY_RE.match(line.rstrip("\r\n"))
            if not match:
                continue
            key = match.group(2).replace("\\\\", "\\")
            self.values[key.lower()] = match.group(4)
            self._line_of[key.lower()] = idx

    # -- saving ----------------------------------------------------------
    def backup(self, backup_dir: str, keep: int = 12) -> None:
        if not self.exists:
            return
        os.makedirs(backup_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = os.path.join(backup_dir, f"addonlist-{stamp}.txt")
        try:
            shutil.copy2(self.path, dest)
        except OSError:
            return
        backups = sorted(f for f in os.listdir(backup_dir) if f.startswith("addonlist-"))
        for old in backups[:-keep]:
            try:
                os.remove(os.path.join(backup_dir, old))
            except OSError:
                pass

    def save(self, backup_dir: str | None = None) -> None:
        if backup_dir:
            self.backup(backup_dir)
        data = "".join(self.lines).encode(self.encoding, "replace")
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "wb") as fp:
                fp.write(data)
            os.replace(tmp, self.path)
        except OSError as exc:
            raise AddonListError(f"写入 addonlist.txt 失败: {exc}") from exc
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        self.exists = True

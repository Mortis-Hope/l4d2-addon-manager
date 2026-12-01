"""Import external mod files (VPK / ZIP / folder) into the game folder.

The importer inspects a container before touching anything: it lists the
archives inside, parses every VPK it finds, classifies it with the same rules
as the library, and proposes concrete destinations so the user can review
before anything is copied.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile

import addoninfo as ai
import archive7z
import weapontype
from archive import ZipArchive, open_archive, sniff
from scanner import classify, is_boilerplate, shader_profile
from vpk import read_entry_text

_ARCHIVE_EXT = {".rar", ".tar", ".gz", ".bz2", ".xz", ".001"}
_SEVEN_EXT = {".7z"}
_MOD_PREFIXES = ("left4dead2/addons/", "addons/", "left4dead2/")
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')


class ImportError_(Exception):
    pass


def safe_name(name: str, maxlen: int = 90) -> str:
    name = _BAD_CHARS.sub("_", (name or "").strip()).strip(" .")
    if len(name) > maxlen:
        stem, ext = os.path.splitext(name)
        name = stem[: maxlen - len(ext)] + ext
    return name or "addon"


def _strip_prefix(name: str) -> str:
    low = name.lower()
    for prefix in _MOD_PREFIXES:
        if low.startswith(prefix):
            return name[len(prefix):]
    return name


def _dedupe_path(path: str, reserved: set[str] | None = None) -> str:
    """`addons/x.vpk` -> `addons/x (2).vpk` when the target already exists."""

    def taken(candidate: str) -> bool:
        if os.path.exists(candidate):
            return True
        return reserved is not None and candidate.lower() in reserved

    if not taken(path):
        return path
    stem, ext = os.path.splitext(path)
    for i in range(2, 100):
        candidate = f"{stem} ({i}){ext}"
        if not taken(candidate):
            return candidate
    raise ImportError_("同名文件过多，请手动改名")


def _is_under(path: str, parent: str) -> bool:
    path = os.path.abspath(path)
    parent = os.path.abspath(parent)
    return path == parent or path.startswith(parent + os.sep)


class Importer:
    def __init__(self, addons_root: str) -> None:
        self.root = os.path.abspath(addons_root)
        self.game_dir = os.path.dirname(self.root)          # .../left4dead2
        self.library = None                                  # set by App
        self._reserved: set[str] = set()                     # targets already planned
        self._seven_cache: dict[str, archive7z.SevenZipArchive] = {}

    # ------------------------------------------------------------------
    # inspection
    # ------------------------------------------------------------------
    @staticmethod
    def _blank(name: str) -> dict:
        return {
            "path": "",
            "name": name,
            "ok": False,
            "container": "unknown",
            "size": 0,
            "title": "",
            "author": "",
            "version": "",
            "kind": "",
            "weapon": None,
            "entries": 0,
            "dirs": [],
            "has_image": False,
            "ops": [],
            "targets": [],
            "conflicts": [],
            "warnings": [],
            "error": None,
        }

    def _target(self, folder: str, name: str) -> str:
        target = _dedupe_path(os.path.join(folder, name), self._reserved)
        self._reserved.add(target.lower())
        return target

    def inspect_many(self, path: str) -> list[dict]:
        """Inspect one path; folders are expanded into one item per mod."""
        path = os.path.abspath(path)
        if not os.path.isdir(path):
            return [self.inspect(path)]
        return self._scan_folder(path)

    def inspect(self, path: str) -> dict:
        path = os.path.abspath(path)
        base = self._blank(os.path.basename(path))
        base["path"] = path
        if not os.path.exists(path):
            base["error"] = "文件不存在"
            return base
        if os.path.isdir(path):
            return self._inspect_folder(path, base)

        ext = os.path.splitext(path)[1].lower()
        base["size"] = os.path.getsize(path)
        if ext in _SEVEN_EXT:
            try:
                return self._inspect_seven(path, base)
            except (OSError, archive7z.SevenZipError) as exc:
                base["container"] = "7z"
                base["error"] = f"无法读取 7z：{exc}"
                return base
        if ext in _ARCHIVE_EXT:
            base["container"] = "archive"
            base["error"] = f"暂不支持 {ext} 压缩包，请先解压出 .vpk / .zip / .7z"
            return base
        kind = sniff(path) if ext in (".vpk", ".zip", "") else "unknown"
        try:
            if kind == "vpk" or ext == ".vpk":
                return self._inspect_vpk(path, base)
            if kind == "zip" or ext == ".zip":
                return self._inspect_zip(path, base)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            base["error"] = f"无法读取：{exc}"
            return base
        base["error"] = "无法识别的文件类型（支持 .vpk / .zip / .7z / 文件夹）"
        return base

    def _inspect_vpk(self, path: str, base: dict) -> dict:
        archive = open_archive(path)
        paths = [entry.path for entry in archive.entries]
        title, author, version = self._meta(archive)
        kind = classify(paths, title or os.path.basename(path), shader_profile(archive))
        base.update({
            "ok": True,
            "container": "vpk",
            "entries": len(paths),
            "title": title or os.path.splitext(os.path.basename(path))[0],
            "author": author,
            "version": version,
            "kind": kind,
            "weapon": weapontype.detect(paths, title) if kind == "weapon" else None,
            "dirs": self._dirs(paths),
            "has_image": bool(archive.find("addonimage.jpg", "addonimage.png")
                              or archive.find_suffix("/addonimage.jpg")),
        })
        target = self._target(self.root, safe_name(os.path.basename(path)))
        base["ops"] = [{"type": "copy", "src": path, "dest": target}]
        base["targets"] = [target]
        base["conflicts"] = self._conflicts(paths)
        return base

    def _inspect_zip(self, path: str, base: dict) -> dict:
        with zipfile.ZipFile(path) as zf:
            names = [i.filename.replace("\\", "/") for i in zf.infolist() if not i.is_dir()]
        return self._inspect_archive(path, names, base, "zip")

    def _seven(self, path: str) -> archive7z.SevenZipArchive:
        archive = self._seven_cache.get(path)
        if archive is None:
            archive = archive7z.SevenZipArchive(path)
            self._seven_cache[path] = archive
        return archive

    def _inspect_seven(self, path: str, base: dict) -> dict:
        archive = self._seven(path)
        return self._inspect_archive(path, [e.path for e in archive.entries], base, "7z")

    def _inspect_archive(self, path: str, names: list[str], base: dict, arc: str) -> dict:
        """Shared planning for zip and 7z containers (`arc` = zip|7z)."""
        label = arc
        base["container"] = label
        base["entries"] = len(names)
        base["dirs"] = self._dirs(names)

        vpks = [n for n in names if n.lower().endswith(".vpk")]
        loose = [n for n in names if n.lower().endswith("addoninfo.txt")]
        plugins = [n for n in names if n.lower().startswith("bin/") and n.lower().endswith(".dll")]
        images = [n for n in names if n.lower().endswith((".jpg", ".png"))]

        if vpks:
            ops, targets = [], []
            for member in vpks:
                filename = safe_name(os.path.basename(member))
                target = self._target(self.root, filename)
                ops.append({"type": "extract", "src": path, "member": member,
                            "dest": target, "arc": arc})
                targets.append(target)
                # keep a matching preview image next to the vpk when present
                stem = os.path.splitext(os.path.basename(member))[0].lower()
                for image in images:
                    if os.path.splitext(os.path.basename(image))[0].lower() == stem:
                        ops.append({
                            "type": "extract", "src": path, "member": image,
                            "dest": os.path.splitext(target)[0] + os.path.splitext(image)[1],
                            "arc": arc,
                        })
                        break
            base.update({"ok": True, "ops": ops, "targets": targets})
            if len(vpks) > 1:
                base["warnings"].append(f"压缩包内有 {len(vpks)} 个 VPK，将全部导入")
            if len(vpks) > 6:
                base["warnings"].append("数量较多，建议先确认是否都需要")
            base["conflicts"] = self._conflicts_from_archive(path, vpks, arc)
            self._annotate_vpk_meta(path, vpks, base, arc)
            return base

        if loose:
            top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
            has_root_info = any(n.lower() == "addoninfo.txt" for n in names)
            if has_root_info:
                prefix, folder = "", os.path.splitext(os.path.basename(path))[0]
            elif len(top_dirs) == 1:
                prefix, folder = next(iter(top_dirs)) + "/", next(iter(top_dirs))
            else:
                prefix, folder = "", os.path.splitext(os.path.basename(path))[0]
            dest_dir = self._target(self.root, safe_name(folder))
            base.update({
                "ok": True,
                "container": f"{label}-folder",
                "ops": [{"type": "extract_tree", "src": path, "prefix": prefix,
                         "dest": dest_dir, "arc": arc}],
                "targets": [dest_dir],
                "title": self._archive_title(path, loose[0], arc),
                "kind": "folder",
                "conflicts": self._conflicts_from_archive(path, names, arc),
            })
            base["warnings"].append("文件夹形式（旧式）模组：管理器列表只显示 VPK，但游戏仍会加载")
            return base

        if plugins:
            dest_dir = os.path.join(self.game_dir, "bin")
            ops = [{"type": "extract", "src": path, "member": m, "arc": arc,
                    "dest": os.path.join(dest_dir, os.path.basename(m))} for m in plugins]
            base.update({"ok": True, "container": f"{label}-plugin", "ops": ops,
                         "targets": [o["dest"] for o in ops],
                         "kind": "plugin"})
            base["warnings"].append("这是插件（DLL），将放入 left4dead2\\bin，而不是 addons")
            return base

        base["error"] = "压缩包里没有找到 .vpk 或 addoninfo.txt"
        return base

    def _inspect_folder(self, path: str, base: dict) -> dict:
        base["container"] = "folder"
        vpks, infos = [], []
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                low = name.lower()
                full = os.path.join(dirpath, name)
                if low.endswith(".vpk"):
                    vpks.append(full)
                elif low == "addoninfo.txt":
                    infos.append(full)
        base["entries"] = len(vpks) + len(infos)
        if vpks:
            ops, targets = [], []
            for vpk in vpks:
                target = self._target(self.root, safe_name(os.path.basename(vpk)))
                ops.append({"type": "copy", "src": vpk, "dest": target})
                targets.append(target)
            base.update({"ok": True, "ops": ops, "targets": targets,
                         "title": os.path.basename(vpks[0]),
                         "kind": classify([], ""), "conflicts": self._conflicts_from_folder(vpks)})
            base["warnings"].append(f"文件夹内有 {len(vpks)} 个 VPK，将复制到 addons")
            return base
        if infos:
            dest_dir = self._target(self.root, safe_name(os.path.basename(path)))
            base.update({
                "ok": True,
                "ops": [{"type": "copy_tree", "src": path, "dest": dest_dir}],
                "targets": [dest_dir],
                "title": self._folder_title(infos[0], os.path.basename(path)),
                "kind": "folder",
            })
            base["warnings"].append("文件夹形式（旧式）模组：管理器列表只显示 VPK，但游戏仍会加载")
            return base
        base["error"] = "文件夹里没有 .vpk 或 addoninfo.txt"
        return base

    # ------------------------------------------------------------------
    # folder scanning
    # ------------------------------------------------------------------
    def _scan_folder(self, root: str) -> list[dict]:
        """Split a folder into individual mods: VPKs, archives, folder addons."""
        root = os.path.abspath(root)
        top_info = os.path.join(root, "addoninfo.txt")
        if os.path.isfile(top_info):
            base = self._blank(os.path.basename(root))
            base["path"] = root
            return [self._inspect_folder(root, base)]

        archives: list[str] = []
        folder_addons: list[str] = []
        unsupported: list[str] = []
        for dirpath, dirnames, filenames in os.walk(root):
            depth = dirpath[len(root):].count(os.sep)
            if depth > 6:
                dirnames[:] = []
                continue
            dirnames[:] = sorted(
                name for name in dirnames
                if not name.startswith((".", "__MACOSX")) and name.lower() not in ("__macosx", "$recycle.bin"))
            lower_names = {name.lower() for name in filenames}
            if "addoninfo.txt" in lower_names and dirpath != root:
                folder_addons.append(dirpath)
                dirnames[:] = []          # its contents belong to that addon
                continue
            for name in filenames:
                low = name.lower()
                full = os.path.join(dirpath, name)
                if low.endswith((".vpk", ".zip", ".7z")):
                    archives.append(full)
                elif os.path.splitext(low)[1] in _ARCHIVE_EXT:
                    unsupported.append(full)

        items: list[dict] = []
        for archive in sorted(archives)[:150]:
            items.append(self.inspect(archive))
        for folder in sorted(folder_addons)[:50]:
            items.append(self._folder_addon_item(folder))
        for path in sorted(unsupported)[:5]:
            item = self._blank(os.path.basename(path))
            item["path"] = path
            item["container"] = "archive"
            item["size"] = os.path.getsize(path) if os.path.isfile(path) else 0
            item["error"] = f"暂不支持 {os.path.splitext(path)[1].lower()} 压缩包，请先解压"
            items.append(item)

        if not items:
            item = self._blank(os.path.basename(root))
            item["path"] = root
            item["container"] = "folder"
            item["error"] = "文件夹里没有找到 .vpk / .zip / addoninfo.txt"
            items.append(item)
        elif len(archives) + len(folder_addons) > 200:
            items.insert(0, self._folder_limit_note(root, len(archives) + len(folder_addons)))
        return items

    def _folder_addon_item(self, folder: str) -> dict:
        info = os.path.join(folder, "addoninfo.txt")
        dest = self._target(self.root, safe_name(os.path.basename(folder)))
        base = self._blank(os.path.basename(folder))
        base.update({
            "path": folder,
            "ok": True,
            "container": "folder",
            "ops": [{"type": "copy_tree", "src": folder, "dest": dest}],
            "targets": [dest],
            "title": self._folder_title(info, os.path.basename(folder)),
            "kind": "folder",
            "entries": sum(len(files) for _dp, _dn, files in os.walk(folder)),
        })
        base["warnings"].append("文件夹形式（旧式）模组：管理器列表只显示 VPK，但游戏仍会加载")
        return base

    def _folder_limit_note(self, root: str, total: int) -> dict:
        item = self._blank(os.path.basename(root))
        item["path"] = root
        item["container"] = "folder"
        item["error"] = f"文件夹内共 {total} 个模组，单次最多导入 200 个，请分目录选择"
        return item

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _dirs(paths: list[str]) -> list[dict]:
        counts: dict[str, int] = {}
        for path in paths:
            top = path.split("/", 1)[0] if "/" in path else "(根目录)"
            counts[top] = counts.get(top, 0) + 1
        return [{"name": k, "count": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:6]]

    @staticmethod
    def _meta(archive) -> tuple[str, str, str]:
        entry = archive.find("addoninfo.txt", "addon_info.txt") or archive.find_suffix("/addoninfo.txt")
        if entry is None:
            return "", "", ""
        meta = ai.parse_addoninfo(read_entry_text(archive, entry))
        return (ai.pick(meta, ai._NAME_KEYS), ai.pick(meta, ai._AUTHOR_KEYS),
                ai.pick(meta, ai._VERSION_KEYS))

    def _member_to_temp(self, archive_path: str, member: str, arc: str) -> str:
        """Extract one member to a temporary file and return its path."""
        suffix = os.path.splitext(member)[1] or ".tmp"
        fd, tmp_path = tempfile.mkstemp(prefix="l4d2_member_", suffix=suffix)
        os.close(fd)
        try:
            if arc == "zip":
                with zipfile.ZipFile(archive_path) as zf, zf.open(member) as src, \
                        open(tmp_path, "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
            else:
                self._seven(archive_path).extract(member, tmp_path)
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
        return tmp_path

    def _annotate_vpk_meta(self, archive_path: str, members: list[str], base: dict,
                           arc: str = "zip") -> None:
        """Fill in title/kind from the first VPK inside the archive."""
        member = members[0]
        tmp_path = None
        try:
            tmp_path = self._member_to_temp(archive_path, member, arc)
            archive = open_archive(tmp_path)
            paths = [e.path for e in archive.entries]
            title, author, version = self._meta(archive)
            kind = classify(paths, title or os.path.basename(member), shader_profile(archive))
            base["title"] = title or os.path.splitext(os.path.basename(member))[0]
            base["author"] = author
            base["version"] = version
            base["kind"] = kind
            base["weapon"] = weapontype.detect(paths, title) if kind == "weapon" else None
            base["has_image"] = bool(archive.find("addonimage.jpg", "addonimage.png")
                                     or archive.find_suffix("/addonimage.jpg"))
        except Exception:  # noqa: BLE001 - metadata is best effort
            base["title"] = os.path.splitext(os.path.basename(member))[0]
        finally:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def _archive_title(self, archive_path: str, member: str, arc: str = "zip") -> str:
        try:
            if arc == "zip":
                with zipfile.ZipFile(archive_path) as zf, zf.open(member) as fp:
                    raw = fp.read(200_000)
            else:
                raw = self._seven(archive_path).read(member)[:200_000]
            for encoding in ("utf-8-sig", "gbk", "latin-1"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            meta = ai.parse_addoninfo(text)
            return ai.pick(meta, ai._NAME_KEYS)
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _folder_title(info_path: str, fallback: str) -> str:
        try:
            with open(info_path, "rb") as fp:
                text = fp.read(200_000).decode("utf-8", "replace")
            return ai.pick(ai.parse_addoninfo(text), ai._NAME_KEYS) or fallback
        except OSError:
            return fallback

    # -- conflict detection ---------------------------------------------
    def _conflicts(self, paths: list[str]) -> list[dict]:
        if not self.library:
            return []
        mine = {p.lower() for p in paths if not is_boilerplate(p.lower())}
        if not mine:
            return []
        hits: dict[str, int] = {}
        for rel, rec in self.library._cache.items():
            theirs = {p.lower() for p in rec.get("paths", []) if not is_boilerplate(p.lower())}
            shared = len(mine & theirs)
            if shared:
                hits[rel] = shared
        result = []
        for rel, count in sorted(hits.items(), key=lambda kv: -kv[1])[:6]:
            rec = self.library._cache[rel]
            result.append({"id": rel, "name": rec.get("name") or rel, "n": count})
        return result

    def _conflicts_from_archive(self, archive_path: str, members: list[str],
                                arc: str = "zip") -> list[dict]:
        member = next((m for m in members if m.lower().endswith(".vpk")), None)
        if not member:
            return []
        tmp_path = None
        try:
            tmp_path = self._member_to_temp(archive_path, member, arc)
            archive = open_archive(tmp_path)
            return self._conflicts([e.path for e in archive.entries])
        except Exception:  # noqa: BLE001
            return []
        finally:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def _conflicts_from_folder(self, vpks: list[str]) -> list[dict]:
        merged: list[dict] = []
        for vpk in vpks[:3]:
            try:
                archive = open_archive(vpk)
                merged.extend(self._conflicts([e.path for e in archive.entries]))
            except Exception:  # noqa: BLE001
                continue
        return merged[:6]

    # ------------------------------------------------------------------
    # execution
    # ------------------------------------------------------------------
    def execute(self, ops: list[dict], move: bool = False) -> list[str]:
        written: list[str] = []
        for op in ops:
            kind = op.get("type")
            dest = op.get("dest")
            if not dest:
                continue
            if kind == "copy":
                written.append(self._copy_file(op["src"], dest, move))
            elif kind == "copy_tree":
                written.append(self._copy_tree(op["src"], dest, move))
            elif kind == "extract":
                written.append(self._extract_member(op["src"], op["member"], dest,
                                                    op.get("arc", "zip")))
            elif kind == "extract_tree":
                written.append(self._extract_tree(op["src"], op.get("prefix", ""), dest,
                                                  op.get("arc", "zip")))
        return [p for p in written if p]

    def _guard(self, dest: str) -> None:
        if not (_is_under(dest, self.root) or _is_under(dest, self.game_dir)):
            raise ImportError_("目标路径超出游戏目录，已拒绝")

    def _copy_file(self, src: str, dest: str, move: bool) -> str:
        self._guard(dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest):
            raise ImportError_(f"目标已存在：{os.path.basename(dest)}")
        if move:
            shutil.move(src, dest)
        else:
            shutil.copy2(src, dest)
        return dest

    def _copy_tree(self, src: str, dest: str, move: bool) -> str:
        self._guard(dest)
        if os.path.exists(dest):
            raise ImportError_(f"目标已存在：{os.path.basename(dest)}")
        if move:
            shutil.move(src, dest)
        else:
            shutil.copytree(src, dest)
        return dest

    def _extract_member(self, archive_path: str, member: str, dest: str,
                        arc: str = "zip") -> str:
        self._guard(dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest):
            raise ImportError_(f"目标已存在：{os.path.basename(dest)}")
        if arc == "7z":
            self._seven(archive_path).extract(member, dest)
            return dest
        with zipfile.ZipFile(archive_path) as zf, zf.open(member) as src, \
                open(dest, "wb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
        return dest

    def _extract_tree(self, archive_path: str, prefix: str, dest: str,
                      arc: str = "zip") -> str:
        self._guard(dest)
        os.makedirs(dest, exist_ok=True)
        prefix = prefix.replace("\\", "/")
        if arc == "7z":
            self._seven(archive_path).extract_tree(prefix, dest)
            return dest
        written = 0
        with zipfile.ZipFile(archive_path) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/")
                if prefix and not name.startswith(prefix):
                    continue
                rel = name[len(prefix):]
                if not rel or rel.startswith("../") or rel.startswith("/") or ":" in rel:
                    continue
                target = os.path.join(dest, rel.replace("/", os.sep))
                if not _is_under(target, dest):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                written += 1
        if not written:
            raise ImportError_("压缩包结构无法识别")
        return dest

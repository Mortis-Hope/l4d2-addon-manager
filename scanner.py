"""Addon library scanner: metadata, classification, conflict detection."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
import time
from collections import Counter, defaultdict

import addoninfo as ai
import weapontype
from archive import ZipArchive, open_archive
from addonlist import AddonList
from vpk import VPKError, read_entry_text

try:  # optional: much smaller cached thumbnails when Pillow is installed
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 200_000_000
except ImportError:  # pragma: no cover - fallback path
    Image = None

THUMB_WIDTH = 960
MEMORY_THUMB_BUDGET = 64 * 1024 * 1024

KIND_META: list[tuple[str, str]] = [
    ("campaign", "战役地图"),
    ("mapasset", "地图素材"),
    ("character", "角色模型"),
    ("weapon", "武器模型"),
    ("material", "材质贴图"),
    ("sound", "音效音乐"),
    ("effect", "特效粒子"),
    ("hud", "界面 HUD"),
    ("plugin", "脚本插件"),
    ("other", "其他"),
]
KIND_LABEL = dict(KIND_META)

_BOILER_EXACT = {
    "addoninfo.txt",
    "addonimage.jpg",
    "addonimage.png",
    "addonimage.vtf",
    "addonimage.bmp",
    "sound/sound.cache",
    "modelsounds.cache",
}
_BOILER_SUFFIX = (".cache", "addoninfo.txt", "addonimage.jpg", "addonimage.png",
                  "addonimage.vtf", "addonimage.bmp")
_BOILER_SCRIPTS = ("scripts/vscripts/director_base_addon.nut",
                   "scripts/vscripts/scriptedmode_addon.nut")

_NAME_RULES: list[tuple[str, tuple[str, ...], int]] = [
    ("campaign", ("地图", "战役", "关卡", "章节", "campaign", "coop"), 2),
    ("character", ("角色", "人物", "幸存者", "感染者", "特感", "女巫", "witch",
                   "tank", "hunter", "smoker", "boomer", "charger", "jockey",
                   "spitter", "佐伊", "尼克", "教练", "路易", "比尔", "弗朗",
                   "罗谢", "埃利", "zoey", "nick", "coach", "louis", "bill",
                   "francis", "rochelle", "ellis"), 2),
    ("weapon", ("替换", "武器", "手枪", "步枪", "冲锋枪", "狙击", "霰弹", "机枪", "近战",
                "砍刀", "小刀", "匕首", "ak47", "m4a1", "awm", "sg552", "mp5", "uzi",
                "mac10", "scar", "汤姆逊", "加特林", "军刀", "斧", "shotgun", "rifle",
                "sniper", "pistol", "smg", "lmg", "melee", "crosshair"), 1),
    ("material", ("材质", "贴图", "纹理", "texture", "skin"), 1),
    ("sound", ("音效", "音频", "声音", "音乐", "配音", "bgm", "voice"), 2),
    ("effect", ("特效", "粒子", "光效", "particle", "trail"), 2),
    ("plugin", ("插件", "脚本", "工具", "修改器", "config"), 2),
    ("hud", ("界面", "hud", "ui"), 2),
]

# "Part 2 / Pack 3 / _p1 / (2) / v1.2" suffixes used to group split addons.
_SERIES_STRIP = [
    re.compile(r"(?:part|pt)\s*\d+\s*$", re.I),
    re.compile(r"[\s_\-]+p\s*\d+\s*$", re.I),
    re.compile(r"[\s_\-]+(?:pack|pak)\s*\d+\s*$", re.I),
    re.compile(r"\s*\(\d+\)\s*$"),
    re.compile(r"[\s_\-]*v?\d+(?:[._]\d+)*\s*$", re.I),
]


def _series_key(name: str) -> str:
    """Normalise a title so split volumes of one addon share a key."""
    raw = os.path.splitext(name or "")[0].strip()
    if not raw or raw.startswith("创意工坊模组"):
        return raw.lower()
    key = raw.lower()
    for pattern in _SERIES_STRIP:
        key = pattern.sub("", key)
    key = key.strip(" _-.")
    # a key that lost everything (pure numbers like "13") must not group
    if len(key) < 2 or not re.search(r"[a-z\u4e00-\u9fff]", key):
        return raw.lower()
    return key


def is_boilerplate(path: str) -> bool:
    low = path.lower()
    if low in _BOILER_EXACT:
        return True
    if low.endswith(_BOILER_SUFFIX):
        return True
    return low in _BOILER_SCRIPTS


_VMT_LINE_RE = re.compile(r'^\s*"?([A-Za-z][A-Za-z0-9_]*)"?\s*$')


def shader_profile(archive, limit: int = 8) -> dict[str, int]:
    """Sample a few .vmt files and count their shader names.

    `SpriteCard` is the particle-sprite shader, so a material pack dominated
    by it is an effect texture pack even without a `particles/` folder.
    """
    counts: Counter = Counter()
    vmts = [entry for entry in archive.entries if entry.path.lower().endswith(".vmt")]
    for entry in vmts[:limit]:
        try:
            raw = archive.read(entry)[:2048]
        except (OSError, VPKError):
            continue
        text = raw.decode("latin-1", "replace").replace("\r", "")
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("//", "{")):
                continue
            match = _VMT_LINE_RE.match(stripped)
            if match:
                counts[match.group(1).lower()] += 1
            break
    return dict(counts)


def _name_kind(title: str) -> str | None:
    name = (title or "").lower()
    best, score = None, 0
    for kind, words, weight in _NAME_RULES:
        hits = sum(weight for w in words if w in name)
        if hits > score:
            best, score = kind, hits
    return best


def classify(paths: list[str], title: str, shaders: dict[str, int] | None = None) -> str:
    """Guess an addon category from its file layout, then its name."""
    low = [p.lower() for p in paths]
    total = len(low) or 1

    def frac(pred) -> float:
        return sum(1 for p in low if pred(p)) / total

    has_models = any(p.startswith("models/") for p in low)
    model_frac = frac(lambda p: p.startswith("models/"))
    particle_frac = frac(lambda p: p.startswith("particles/"))
    kind_by_name = _name_kind(title)

    # 1. anything shipping a playable map is a campaign
    if any(p.startswith("maps/") and p.endswith(".bsp") for p in low) or \
            any(p.startswith("missions/") for p in low):
        return "campaign"

    # 2. model-level evidence. Character evidence must be meaningful relative
    #    to the package size: 6 human models inside a 3000-file prop pack are
    #    not a character replacement.
    char_sig = weapontype.character_signature(paths)
    if char_sig and char_sig / total >= 0.02:
        return "character"
    weapon_sig = weapontype.weapon_signature(paths)
    if weapon_sig and weapon_sig / total >= 0.02:
        return "weapon"

    # particle-sprite materials are hard evidence for an effect texture pack
    if shaders:
        sampled = sum(shaders.values())
        if sampled and shaders.get("spritecard", 0) / sampled >= 0.6:
            return "effect"

    # effect packs are sometimes named like weapon skins; only trust the name
    # when no weapon or character models are present
    if kind_by_name == "effect" and (particle_frac >= 0.02 or "粒子" in (title or "")):
        return "effect"

    # 3. model replacements: name hint, then prop/effect model packs, then the
    #    generic "models dominate" fallback
    if has_models:
        if kind_by_name == "character":
            return "character"
        if kind_by_name == "weapon":
            return "weapon"
        props_frac = frac(lambda p: p.startswith(("models/props", "models/effects",
                                                  "models/gibs", "models/destruction")))
        if props_frac >= 0.5:
            return "mapasset"
        if model_frac >= 0.5:
            return "character"

    # 4. scripts / plugins: a single l4n sound config inside a texture pack
    #    must not turn the whole addon into a plugin
    bin_frac = frac(lambda p: p.startswith("bin/"))
    l4n_frac = frac(lambda p: p.startswith("l4n/"))
    script_frac = frac(lambda p: p.startswith(("scripts/", "cfg/")))
    if bin_frac > 0 or l4n_frac >= 0.2 or script_frac >= 0.3:
        return "plugin"

    # 5. UI mods live in resource/ and materials/vgui/
    ui_frac = frac(lambda p: p.startswith(("resource/", "materials/vgui/")))
    if ui_frac >= 0.3:
        return "hud"
    if particle_frac >= 0.1:
        return "effect"
    if frac(lambda p: p.startswith("sound/")) >= 0.5:
        return "sound"
    if kind_by_name in ("weapon", "character", "effect", "plugin", "hud", "sound"):
        return kind_by_name
    if frac(lambda p: p.startswith("materials/")) >= 0.4:
        return "material"
    if kind_by_name:
        return kind_by_name

    dominant = Counter(p.split("/", 1)[0] for p in low if "/" in p).most_common(1)
    if dominant:
        top = dominant[0][0]
        return {"materials": "material", "models": "character", "sound": "sound",
                "maps": "campaign", "particles": "effect", "scripts": "plugin",
                "resource": "hud"}.get(top, "other")
    return "other"


class Library:
    """Scans the addons directory and keeps parsed metadata in memory/on disk."""

    CACHE_VERSION = 4

    def __init__(self, root: str, data_dir: str) -> None:
        self.root = os.path.abspath(root)
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.cache_path = os.path.join(self.data_dir, "cache.json")
        self.backup_dir = os.path.join(self.data_dir, "backups")
        self._lock = threading.RLock()
        self._cache: dict[str, dict] = {}
        self._dirty = False
        self._load_cache()
        self._thumb_mem: dict[str, bytes] = {}
        self._thumb_bytes = 0
        self._thumb_sem = threading.Semaphore(4)
        self._thumb_dir = os.path.join(self.data_dir, "thumbs")
        os.makedirs(self._thumb_dir, exist_ok=True)
        self._clean_legacy_thumbs()

    def _clean_legacy_thumbs(self) -> None:
        """Old builds cached raw (up to 34 MB) images with an .img suffix."""
        try:
            for name in os.listdir(self._thumb_dir):
                if name.endswith(".img"):
                    try:
                        os.remove(os.path.join(self._thumb_dir, name))
                    except OSError:
                        pass
        except OSError:
            pass

    # -- cache -----------------------------------------------------------
    def _load_cache(self) -> None:
        try:
            with open(self.cache_path, "r", encoding="utf-8") as fp:
                raw = json.load(fp)
        except (OSError, ValueError):
            return
        if raw.get("version") != self.CACHE_VERSION:
            return
        self._cache = raw.get("addons", {})

    def _save_cache(self) -> None:
        if not self._dirty:
            return
        payload = {"version": self.CACHE_VERSION, "addons": self._cache}
        tmp = self.cache_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, self.cache_path)
            self._dirty = False
        except OSError:
            pass

    # -- addonlist -------------------------------------------------------
    def addonlist_path(self) -> str:
        return os.path.join(self.root, "..", "addonlist.txt")

    def load_addonlist(self) -> AddonList:
        return AddonList(os.path.normpath(self.addonlist_path()))

    # -- scanning --------------------------------------------------------
    def _iter_vpks(self):
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                if name.lower().endswith(".vpk"):
                    yield os.path.join(dirpath, name)

    def _sidecar_image(self, vpk_path: str) -> str | None:
        folder = os.path.dirname(vpk_path)
        stem = os.path.splitext(os.path.basename(vpk_path))[0]
        try:
            names = os.listdir(folder)
        except OSError:
            return None
        lowered = {n.lower(): n for n in names}
        for ext in (".jpg", ".jpeg", ".png"):
            hit = lowered.get((stem + ext).lower())
            if hit:
                return os.path.join(folder, hit)
        return None

    def _parse(self, path: str) -> dict:
        rec = {"error": None, "name": "", "author": "", "version": "", "desc": "",
               "entries": 0, "paths": [], "image": None, "format": "vpk", "sig": "",
               "shaders": {}}
        try:
            archive = open_archive(path)
        except Exception as exc:  # noqa: BLE001 - corrupted container, keep it listed
            rec["error"] = f"{type(exc).__name__}: {exc}"
            return rec
        rec["format"] = getattr(archive, "format", "vpk")
        paths = [e.path for e in archive.entries]
        rec["entries"] = len(paths)
        rec["paths"] = paths
        rec["sig"] = hashlib.sha1(
            "\n".join(sorted(p.lower() for p in paths)).encode("utf-8", "replace")
        ).hexdigest()[:16]
        info_entry = (archive.find("addoninfo.txt", "addon_info.txt")
                      or archive.find_suffix("/addoninfo.txt"))
        if info_entry is not None:
            meta = ai.parse_addoninfo(read_entry_text(archive, info_entry))
            rec["name"] = ai.pick(meta, ai._NAME_KEYS)
            rec["author"] = ai.pick(meta, ai._AUTHOR_KEYS)
            rec["version"] = ai.pick(meta, ai._VERSION_KEYS)
            rec["desc"] = ai.pick(meta, ai._DESC_KEYS)
        img = (archive.find("addonimage.jpg", "addonimage.png", "addonimage.bmp")
               or archive.find_suffix("/addonimage.jpg"))
        if img is not None:
            rec["image"] = "vpk"
        if self._sidecar_image(path):
            rec["image"] = "sidecar"
        rec["shaders"] = shader_profile(archive)
        if isinstance(archive, ZipArchive):
            archive.close()
        return rec

    def scan(self, force: bool = False) -> dict:
        with self._lock:
            started = time.time()
            addonlist = self.load_addonlist()
            records: dict[str, dict] = {}
            for path in sorted(self._iter_vpks()):
                rel = os.path.relpath(path, self.root).replace("\\", "/")
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                cached = self._cache.get(rel)
                if (not force and cached and cached.get("size") == st.st_size
                        and cached.get("mtime") == round(st.st_mtime, 3)):
                    rec = cached
                else:
                    rec = self._parse(path)
                    rec["size"] = st.st_size
                    rec["mtime"] = round(st.st_mtime, 3)
                    self._cache[rel] = rec
                    self._dirty = True
                records[rel] = rec
            # drop cache entries for files that disappeared
            stale = [k for k in self._cache if k not in records]
            if stale:
                for key in stale:
                    self._cache.pop(key, None)
                self._dirty = True
            self._save_cache()
            return self._build_state(records, addonlist, started)

    def _build_state(self, records: dict[str, dict], addonlist: AddonList,
                     started: float) -> dict:
        addons: list[dict] = []
        for rel, rec in records.items():
            filename = rel.rsplit("/", 1)[-1]
            folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
            stem = os.path.splitext(filename)[0]
            workshop_id = stem if folder == "workshop" and ai.looks_like_workshop_id(stem) else None
            title = ai.clean_title(rec.get("name", ""), stem)
            if workshop_id and not rec.get("name"):
                title = f"创意工坊模组 {workshop_id}"
            kind = classify(rec.get("paths", []), title, rec.get("shaders"))
            weapon = (weapontype.detect(rec.get("paths", []), title)
                      if kind == "weapon" else None)
            addons.append({
                "id": rel,
                "file": filename,
                "folder": folder,
                "workshop_id": workshop_id,
                "name": title,
                "has_title": bool(rec.get("name")),
                "author": rec.get("author", ""),
                "version": rec.get("version", ""),
                "desc": rec.get("desc", ""),
                "kind": kind,
                "weapon": weapon,
                "format": rec.get("format", "vpk"),
                "size": rec.get("size", 0),
                "mtime": rec.get("mtime", 0),
                "entries": rec.get("entries", 0),
                "image": rec.get("image"),
                "error": rec.get("error"),
                "sig": rec.get("sig", ""),
            })

        self._merge_series(addons, records)

        conflicts, counts, partners = self._conflicts(records)
        for addon in addons:
            addon["conflict"] = counts.get(addon["id"], 0)
            addon["partners"] = len(partners.get(addon["id"], []))

        dupes = self._duplicates(addons)
        for addon in addons:
            addon["dupe"] = dupes.get(addon["id"])

        by_id = {a["id"]: a for a in addons}
        for pair in conflicts:
            pair["a_name"] = by_id[pair["a"]]["name"] if pair["a"] in by_id else pair["a"]
            pair["b_name"] = by_id[pair["b"]]["name"] if pair["b"] in by_id else pair["b"]

        total_size = sum(a["size"] for a in addons)
        kinds = Counter(a["kind"] for a in addons)
        enabled = 0
        for addon in addons:
            state = addonlist.state_of(addon["id"])
            addon["in_list"] = state is not None
            addon["enabled"] = (state or "1").strip() == "1"
            if addon["enabled"]:
                enabled += 1

        return {
            "root": self.root,
            "addonlist_path": os.path.normpath(self.addonlist_path()),
            "addonlist_exists": addonlist.exists,
            "addons": addons,
            "stats": {
                "total": len(addons),
                "enabled": enabled,
                "disabled": len(addons) - enabled,
                "size": total_size,
                "workshop": sum(1 for a in addons if a["workshop_id"]),
                "local": sum(1 for a in addons if not a["workshop_id"]),
                "errors": sum(1 for a in addons if a["error"]),
                "kinds": dict(kinds),
            },
            "kinds": [{"key": k, "label": v} for k, v in KIND_META],
            "weapon_slots": [{"key": k, "label": v} for k, v in weapontype.SLOTS],
            "conflicts": conflicts,
            "dupes": [list(v) for v in self._dupe_groups(addons)],
            "scanned_at": time.time(),
            "scan_ms": int((time.time() - started) * 1000),
        }

    # -- analysis --------------------------------------------------------
    def _merge_series(self, addons: list[dict], records: dict[str, dict]) -> None:
        """Group split volumes of one addon ("Pack 2", "_p3", "(2)").

        Volumes are matched by title *or* file name, because a translated
        addoninfo title often differs from the file name of its siblings.
        When a series contains a playable map, its asset packs are filed with
        the campaign instead of showing up as orphan materials.
        """
        parent = {addon["id"]: addon["id"] for addon in addons}

        def find(item: str) -> str:
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        def union(left: str, right: str) -> None:
            root_l, root_r = find(left), find(right)
            if root_l != root_r:
                parent[root_r] = root_l

        owner: dict[str, str] = {}
        for addon in addons:
            for key in {_series_key(addon["name"]), _series_key(addon["file"])}:
                if not key or len(key) < 2:
                    continue
                if key in owner:
                    union(owner[key], addon["id"])
                else:
                    owner[key] = addon["id"]

        groups: dict[str, list[dict]] = defaultdict(list)
        for addon in addons:
            groups[find(addon["id"])].append(addon)

        for group in groups.values():
            if len(group) < 2:
                continue
            playable = [
                addon for addon in group
                if addon["kind"] == "campaign" and any(
                    (p.lower().startswith("maps/") and p.lower().endswith(".bsp"))
                    or p.lower().startswith("missions/")
                    for p in records[addon["id"]].get("paths", []))
            ]
            if not playable:
                continue
            for addon in group:
                if addon["kind"] not in ("material", "character", "mapasset", "other"):
                    continue
                paths = records[addon["id"]].get("paths", [])
                if paths and weapontype.weapon_signature(paths) / len(paths) >= 0.02:
                    continue
                addon["kind"] = "campaign"
                addon["series"] = playable[0]["name"]

    def _conflicts(self, records: dict[str, dict]) -> tuple[list[dict], dict, dict]:
        path_map: dict[str, list[str]] = defaultdict(list)
        for rel, rec in records.items():
            seen = set()
            for path in rec.get("paths", []):
                low = path.lower()
                if low in seen or is_boilerplate(low):
                    continue
                seen.add(low)
                path_map[low].append(rel)
        pair_paths: dict[tuple[str, str], list[str]] = defaultdict(list)
        for path, ids in path_map.items():
            if len(ids) < 2 or len(ids) > 8:
                continue
            ids.sort()
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    pair_paths[(ids[i], ids[j])].append(path)
        counts: Counter = Counter()
        partners: dict[str, set] = defaultdict(set)
        pairs: list[dict] = []
        for (a, b), paths in pair_paths.items():
            n = len(paths)
            if n < 2:
                continue
            counts[a] += n
            counts[b] += n
            partners[a].add(b)
            partners[b].add(a)
            pairs.append({"a": a, "b": b, "n": n,
                          "samples": paths[:6],
                          "ratio": round(n / max(1, min(records[a].get("entries", 1),
                                                       records[b].get("entries", 1))), 3)})
        pairs.sort(key=lambda p: (-p["n"], -p["ratio"]))
        return pairs[:400], counts, partners

    def _dupe_groups(self, addons: list[dict]) -> list[list[str]]:
        groups: dict[str, list[str]] = defaultdict(list)
        for addon in addons:
            if addon["sig"]:
                groups[addon["sig"]].append(addon["id"])
        return [sorted(v) for v in groups.values() if len(v) > 1]

    def _duplicates(self, addons: list[dict]) -> dict[str, int]:
        result: dict[str, int] = {}
        for idx, group in enumerate(self._dupe_groups(addons)):
            for addon_id in group:
                result[addon_id] = idx
        return result

    # -- images ----------------------------------------------------------
    def thumbnail(self, addon_id: str) -> bytes | None:
        rec = self._cache.get(addon_id)
        if rec is None:
            return None
        hit = self._thumb_mem.get(addon_id)
        if hit is not None:
            return hit
        digest = hashlib.sha1(addon_id.encode("utf-8")).hexdigest()
        disk = os.path.join(self._thumb_dir, digest + ".jpg")
        if os.path.isfile(disk):
            try:
                with open(disk, "rb") as fp:
                    data = fp.read()
                self._remember(addon_id, data)
                return data
            except OSError:
                pass
        raw = None
        path = os.path.join(self.root, addon_id.replace("/", os.sep))
        sidecar = self._sidecar_image(path)
        if sidecar:
            try:
                with open(sidecar, "rb") as fp:
                    raw = fp.read()
            except OSError:
                raw = None
        if raw is None and rec.get("image") == "vpk":
            raw = self._extract_image(path)
        if not raw:
            return None
        data = self._shrink(raw)
        self._remember(addon_id, data)
        try:
            with open(disk, "wb") as fp:
                fp.write(data)
        except OSError:
            pass
        return data

    def _remember(self, addon_id: str, data: bytes) -> None:
        if len(self._thumb_mem) >= 200 or self._thumb_bytes + len(data) > MEMORY_THUMB_BUDGET:
            self._thumb_mem.clear()
            self._thumb_bytes = 0
        self._thumb_mem[addon_id] = data
        self._thumb_bytes += len(data)

    def _shrink(self, data: bytes) -> bytes:
        """Downscale to a card-sized JPEG when Pillow is available."""
        if Image is None or len(data) < 8 or len(data) > 80 * 1024 * 1024:
            return data
        with self._thumb_sem:
            try:
                with Image.open(io.BytesIO(data)) as image:
                    # JPEG draft mode decodes huge images at a fraction of the
                    # resolution, which is all a card preview needs.
                    try:
                        image.draft("RGB", (THUMB_WIDTH, THUMB_WIDTH))
                    except (ValueError, AttributeError):
                        pass
                    image = image.convert("RGB")
                    if image.width > THUMB_WIDTH or image.height > THUMB_WIDTH:
                        image.thumbnail((THUMB_WIDTH, THUMB_WIDTH), Image.LANCZOS)
                    out = io.BytesIO()
                    image.save(out, "JPEG", quality=85, optimize=True, progressive=True)
                    return out.getvalue()
            except Exception:  # noqa: BLE001 - broken image: serve original bytes
                return data

    @staticmethod
    def _extract_image(path: str) -> bytes | None:
        try:
            archive = open_archive(path)
        except Exception:  # noqa: BLE001 - unreadable archive, no preview
            return None
        entry = (archive.find("addonimage.jpg", "addonimage.png", "addonimage.bmp")
                 or archive.find_suffix("/addonimage.jpg"))
        if entry is None:
            return None
        try:
            data = archive.read(entry)
        except (OSError, VPKError):
            return None
        finally:
            if isinstance(archive, ZipArchive):
                archive.close()
        return data or None

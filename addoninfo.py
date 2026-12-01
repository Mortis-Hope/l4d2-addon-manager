"""L4D2 addon metadata: parse `addoninfo.txt` and derive display fields."""
from __future__ import annotations

import re

import keyvalues

_ROOT_KEYS = ("addoninfo", "addon_info", "addon")
_NAME_KEYS = ("name", "addontitle", "title", "addonname")
_AUTHOR_KEYS = ("author", "creator", "maker")
_VERSION_KEYS = ("version", "ver")
_DESC_KEYS = ("description", "desc", "info", "about")

# Workshop IDs are 9-10 digit numbers that L4D2 uses as file names.
_WORKSHOP_RE = re.compile(r"^\d{5,12}$")


def parse_addoninfo(text: str) -> dict:
    """Return a flat, lower-cased metadata dict (empty when unparseable)."""
    if not text or not text.strip():
        return {}
    try:
        kv = keyvalues.parse(text)
    except (keyvalues.KeyValuesError, RecursionError):
        return {}
    for _ in range(2):  # tolerate "addoninfo { addoninfo { ... } }"
        if len(kv) == 1:
            only = next(iter(kv.values()))
            if isinstance(only, dict):
                kv = only
                continue
        break
    flat: dict[str, str] = {}
    for key, value in kv.items():
        if isinstance(value, dict):
            continue
        key = key.strip().lower().lstrip("\ufeff")
        if not key:
            continue
        flat[key] = " ".join(str(value).split())
    return flat


def pick(meta: dict, keys) -> str:
    for key in keys:
        value = meta.get(key)
        if value:
            return value
    return ""


def clean_title(title: str, fallback: str) -> str:
    """Prefer a readable addoninfo title, otherwise the file name."""
    title = (title or "").strip()
    if len(title) > 120:
        title = title[:117] + "…"
    return title or fallback


def strip_workshop_prefix(name: str) -> str:
    """Turn `2822931414.vpk` into `2822931414`."""
    stem = name
    if stem.lower().endswith(".vpk"):
        stem = stem[:-4]
    return stem


def looks_like_workshop_id(stem: str) -> bool:
    return bool(_WORKSHOP_RE.match(stem or ""))

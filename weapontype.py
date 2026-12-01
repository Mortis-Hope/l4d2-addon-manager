"""Fine-grained weapon classification for L4D2 addons.

L4D2 addons replace a specific weapon by shipping its `v_`/`w_` models
(and sometimes `scripts/weapon_*.txt`).  The model suffix is the most
reliable signal for which slot an addon targets, so the weapon table below
maps those suffixes to a slot and a display name.
"""
from __future__ import annotations

import re
from collections import Counter

# slot key, Chinese label (order = display order)
SLOTS: list[tuple[str, str]] = [
    ("rifle", "步枪"),
    ("smg", "冲锋枪"),
    ("pistol", "手枪"),
    ("shotgun", "霰弹枪"),
    ("sniper", "狙击枪"),
    ("lmg", "机枪"),
    ("melee", "近战武器"),
    ("thrown", "投掷物"),
    ("item", "医疗 / 道具"),
    ("launcher", "特殊武器"),
    ("other", "其他武器"),
]
SLOT_LABEL = dict(SLOTS)
SLOT_ORDER = {key: i for i, (key, _) in enumerate(SLOTS)}

# model suffix -> (slot, display name)
WEAPONS: dict[str, tuple[str, str]] = {
    # --- pistols -------------------------------------------------------
    "pistol": ("pistol", "手枪"),
    "pistola": ("pistol", "手枪"),
    "pistol_a": ("pistol", "手枪"),
    "pistol_b": ("pistol", "手枪"),
    "pistol_a_dual": ("pistol", "双持手枪"),
    "dual_pistol": ("pistol", "双持手枪"),
    "dual_pistola": ("pistol", "双持手枪"),
    "pistol_magnum": ("pistol", "马格南"),
    "magnum": ("pistol", "马格南"),
    "desert_eagle": ("pistol", "马格南"),
    # --- SMGs ----------------------------------------------------------
    "smg": ("smg", "乌兹"),
    "smg_uzi": ("smg", "乌兹"),
    "smg_a": ("smg", "MAC-10"),
    "silenced_smg": ("smg", "MAC-10"),
    "smg_silenced": ("smg", "MAC-10"),
    "smg_mp5": ("smg", "MP5"),
    "mp5navy": ("smg", "MP5"),
    "mp5": ("smg", "MP5"),
    # --- rifles --------------------------------------------------------
    "rifle": ("rifle", "M16"),
    "rifle_m16a2": ("rifle", "M16"),
    "m16": ("rifle", "M16"),
    "rifle_ak47": ("rifle", "AK-47"),
    "ak47": ("rifle", "AK-47"),
    "desert_rifle": ("rifle", "SCAR"),
    "rifle_desert": ("rifle", "SCAR"),
    "scar": ("rifle", "SCAR"),
    "rifle_sg552": ("rifle", "SG552"),
    "rif_sg552": ("rifle", "SG552"),
    "sg552": ("rifle", "SG552"),
    "aug": ("rifle", "AUG"),
    # --- machine guns ---------------------------------------------------
    "m60": ("lmg", "M60"),
    "rifle_m60": ("lmg", "M60"),
    "machinegun_m60": ("lmg", "M60"),
    "minigun": ("lmg", "加特林"),
    # --- shotguns -------------------------------------------------------
    "shotgun": ("shotgun", "泵动霰弹"),
    "pumpshotgun": ("shotgun", "泵动霰弹"),
    "shotgun_pumpshotgun": ("shotgun", "泵动霰弹"),
    "chrome_shotgun": ("shotgun", "铬合金霰弹"),
    "shotgun_chrome": ("shotgun", "铬合金霰弹"),
    "autoshotgun": ("shotgun", "自动霰弹"),
    "auto_shotgun": ("shotgun", "自动霰弹"),
    "autoshot_m4super": ("shotgun", "M1014"),
    "shotgun_spas": ("shotgun", "SPAS-12"),
    "auto_shotgun_spas": ("shotgun", "SPAS-12"),
    "spas": ("shotgun", "SPAS-12"),
    # --- sniper rifles --------------------------------------------------
    "hunting_rifle": ("sniper", "猎枪"),
    "sniper": ("sniper", "猎枪"),
    "sniper_military": ("sniper", "军用狙击"),
    "sniper_scout": ("sniper", "Scout"),
    "snip_scout": ("sniper", "Scout"),
    "scout": ("sniper", "Scout"),
    "sniper_awp": ("sniper", "AWP"),
    "snip_awp": ("sniper", "AWP"),
    "awp": ("sniper", "AWP"),
    "longbow": ("sniper", "长弓 DMR"),
    "dmr": ("sniper", "DMR"),
    # --- launchers ------------------------------------------------------
    "grenade_launcher": ("launcher", "榴弹发射器"),
    "rocket_launcher": ("launcher", "火箭筒"),
    # --- throwables / items --------------------------------------------
    "molotov": ("thrown", "燃烧瓶"),
    "pipe_bomb": ("thrown", "土制炸弹"),
    "vomitjar": ("thrown", "胆汁瓶"),
    "medkit": ("item", "医疗包"),
    "eq_medkit": ("item", "医疗包"),
    "medkit_ref": ("item", "医疗包"),
    "pills": ("item", "止痛药"),
    "adrenaline": ("item", "肾上腺素"),
    "defibrillator": ("item", "除颤器"),
    # --- melee ----------------------------------------------------------
    "crowbar": ("melee", "撬棍"),
    "knife": ("melee", "小刀"),
    "knife_t": ("melee", "小刀"),
    "machete": ("melee", "砍刀"),
    "katana": ("melee", "武士刀"),
    "chainsaw": ("melee", "电锯"),
    "fireaxe": ("melee", "消防斧"),
    "baseball_bat": ("melee", "棒球棍"),
    "cricket_bat": ("melee", "板球棒"),
    "cricketbat": ("melee", "板球棒"),
    "tonfa": ("melee", "警棍"),
    "shovel": ("melee", "铁铲"),
    "pitchfork": ("melee", "干草叉"),
    "frying_pan": ("melee", "平底锅"),
    "golfclub": ("melee", "高尔夫球杆"),
    "golf_club": ("melee", "高尔夫球杆"),
    "electric_guitar": ("melee", "电吉他"),
    "guitar": ("melee", "电吉他"),
    "riotshield": ("melee", "防暴盾"),
    "mop": ("melee", "拖把"),
}

# ids that describe a framework/manifest rather than a concrete weapon
_IGNORED_IDS = {
    "melee", "melee_manifest", "manifest", "arc9", "attachments", "apex",
    "oe", "shu", "models", "v_models", "w_models", "arms", "viewmodel",
    "worldmodel", "base", "custom", "weapon", "rifle_base",
}

_MODEL_RE = re.compile(r"(?:^|/)(?:v|w)_([a-z0-9_]+?)(?:\.dx90)?\.(?:mdl|vtx|vvd|phy|ani|vjs)$")
_SCRIPT_RE = re.compile(r"^scripts/(?:weapon_([a-z0-9_]+)|melee/([a-z0-9_]+))\.txt$")
_CHAR_MODEL_RE = re.compile(r"^(?:arms_|claw_|.*_arms$)")

# Texture-only weapon skins replace the materials of an existing weapon model,
# e.g. materials/models/v_models/weapons/shotgun/v_shotgun_a.vmt
_MAT_WEAPON_RE = re.compile(
    r"^materials/models/(?:(?:v_models|w_models)/)?weapons/([a-z0-9_]+)/")
_MAT_SLOT = {
    "shotgun": "shotgun", "pumpshotgun": "shotgun", "autoshotgun": "shotgun",
    "sniper": "sniper", "hunting_rifle": "sniper", "smg": "smg", "rifle": "rifle",
    "pistol": "pistol", "melee": "melee", "lmg": "lmg", "machinegun": "lmg",
    "grenade": "launcher", "launcher": "launcher",
}

# name keywords used when a mod ships only textures (no model files)
_NAME_SLOT_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("melee", ("近战", "砍刀", "小刀", "匕首", "电锯", "球棒", "撬棍", "消防斧",
               "平底锅", "吉他", "铁铲", "干草叉", "警棍", "防暴盾", "拖把",
               "crowbar", "machete", "katana", "chainsaw", "knife", "tonfa",
               "shovel", "pitchfork", "cricket", "baseball bat", "fire axe", "melee")),
    ("sniper", ("狙击", "猎枪", "awp", "scout", "dmr", "sniper", "hunting rifle")),
    ("shotgun", ("霰弹", "散弹", "喷子", "铁喷", "shotgun", "spas", "m1014", "autoshotgun")),
    ("smg", ("冲锋枪", "smg", "uzi", "mac10", "mac-10", "mp5", "汤姆逊", "p90", "维克托")),
    ("lmg", ("机枪", "m60", "lmg", "加特林")),
    ("rifle", ("步枪", "ak47", "ak-47", "ak12", "m4a1", "m16", "scar", "sg552",
               "hk416", "ar15", "aug", "rifle")),
    ("pistol", ("手枪", "左轮", "马格南", "沙鹰", "pistol", "magnum", "eagle")),
    ("item", ("医疗包", "止痛药", "肾上腺素", "除颤", "药瓶", "medkit")),
    ("thrown", ("燃烧瓶", "土制炸弹", "胆汁瓶", "molotov", "pipe bomb")),
    ("launcher", ("榴弹", "发射器", "火箭筒", "launcher")),
]


_NAME_TARGETS: list[tuple[str, tuple[str, ...]]] = [
    ("泵动霰弹", ("pump shotgun", "pumpshotgun", "铁喷", "喷子")),
    ("猎枪", ("hunting rifle", "hunting")),
    ("自动霰弹", ("autoshotgun", "auto shotgun", "自动霰弹")),
    ("军用狙击", ("military sniper", "sniper military")),
    ("棒球棍", ("棒球棍", "baseball")),
    ("板球棒", ("板球棒", "板球", "cricket")),
    ("砍刀", ("砍刀", "machete")),
    ("小刀", ("小刀", "匕首", "knife")),
    ("撬棍", ("撬棍", "crowbar")),
    ("消防斧", ("消防斧", "斧", "axe")),
    ("电锯", ("电锯", "chainsaw")),
    ("武士刀", ("武士刀", "katana")),
    ("平底锅", ("平底锅", "pan")),
    ("电吉他", ("电吉他", "吉他", "guitar")),
    ("高尔夫球杆", ("高尔夫", "golf")),
    ("警棍", ("警棍", "tonfa")),
    ("铁铲", ("铁铲", "铲", "shovel")),
    ("干草叉", ("干草叉", "pitchfork")),
    ("AK-47", ("ak47", "ak-47", "ak12")),
    ("M16", ("m16", "m4a1")),
    ("SCAR", ("scar",)),
    ("SG552", ("sg552",)),
    ("AWP", ("awp",)),
    ("Scout", ("scout",)),
    ("SPAS-12", ("spas",)),
    ("M1014", ("m1014",)),
    ("MP5", ("mp5",)),
    ("乌兹", ("uzi",)),
    ("MAC-10", ("mac10", "mac-10")),
    ("M60", ("m60",)),
    ("马格南", ("马格南", "沙鹰", "magnum")),
    ("医疗包", ("医疗包", "medkit")),
    ("榴弹发射器", ("榴弹", "launcher")),
]


def _name_target(name: str) -> str | None:
    for label, words in _NAME_TARGETS:
        if any(word in name for word in words):
            return label
    return None


def model_ids(paths: list[str]) -> Counter:
    """Count the `v_`/`w_` model suffixes and weapon scripts in a file list."""
    counts: Counter = Counter()
    for path in paths:
        low = path.lower()
        match = _MODEL_RE.search(low)
        if match:
            counts[match.group(1)] += 1
            continue
        match = _SCRIPT_RE.match(low)
        if match:
            name = match.group(1) or match.group(2)
            counts[name] += 1
    return counts


def lookup(model_id: str) -> tuple[str, str] | None:
    """Resolve a model suffix, tolerating trailing digits (`crowbar0`)."""
    key = model_id.lower()
    for _ in range(3):
        if key in WEAPONS:
            return WEAPONS[key]
        if key and key[-1].isdigit():
            key = key[:-1]
            continue
        break
    return None


def is_character_model(model_id: str) -> bool:
    return bool(_CHAR_MODEL_RE.match(model_id.lower()))


def material_weapon_slots(paths: list[str]) -> Counter:
    """Slots targeted by texture-only weapon skins (no v_/w_ models shipped)."""
    counts: Counter = Counter()
    for path in paths:
        match = _MAT_WEAPON_RE.match(path.lower())
        if not match:
            continue
        slot = _MAT_SLOT.get(match.group(1))
        if slot:  # unknown sub-folders (custom weapon frameworks) carry no vote
            counts[slot] += 1
    return counts


def character_signature(paths: list[str]) -> int:
    """How strongly the file list looks like survivor / infected models."""
    score = 0
    for path in paths:
        low = path.lower()
        if "/arms/" in low:
            score += 3
        if low.startswith(("models/survivors/", "models/infected/", "models/humans/")):
            score += 3
    for model_id, count in model_ids(paths).items():
        if is_character_model(model_id):
            score += 5 * count
    return score


def weapon_signature(paths: list[str]) -> int:
    score = 0
    for model_id, count in model_ids(paths).items():
        if lookup(model_id):
            score += count
    score += sum(material_weapon_slots(paths).values())
    return score


def detect(paths: list[str], title: str) -> dict:
    """Return {slot, label, targets, confidence} for a weapon addon."""
    counts = model_ids(paths)
    slot_votes: Counter = Counter()
    targets: Counter = Counter()
    for model_id, count in counts.items():
        if model_id in _IGNORED_IDS:
            continue
        hit = lookup(model_id)
        if not hit:
            continue
        slot, label = hit
        slot_votes[slot] += count
        targets[label] += count

    confidence = "model"
    name = (title or "").lower()
    if not slot_votes:
        mat_slots = material_weapon_slots(paths)
        if mat_slots:
            slot_votes.update(mat_slots)
            confidence = "material"
    if not slot_votes:
        confidence = "name"
        for slot, words in _NAME_SLOT_RULES:
            if any(word in name for word in words):
                slot_votes[slot] += 1
                break

    if not slot_votes:
        return {"slot": "other", "label": SLOT_LABEL["other"], "targets": [], "confidence": "none"}

    slot = sorted(slot_votes.items(), key=lambda kv: (-kv[1], SLOT_ORDER.get(kv[0], 99)))[0][0]
    target_list = [label for label, _ in targets.most_common(4)]
    if not target_list:
        guess = _name_target(name)
        if guess:
            target_list = [guess]
    return {
        "slot": slot,
        "label": SLOT_LABEL.get(slot, "其他武器"),
        "targets": target_list,
        "confidence": confidence,
    }

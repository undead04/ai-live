"""Deterministic static Pokédex knowledge (Abilities, Items, Move effects, Stats, Matchups)."""

import functools
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from poke_env.battle.move import Move
from poke_env.battle.move_category import MoveCategory
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.pokemon_type import PokemonType
from poke_env.battle.status import Status
from poke_env.data import GenData


def _norm_id(val: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (val or "").lower())


MOLD_BREAKER_ABILITIES = {"moldbreaker", "teravolt", "turboblaze"}

EXPLOSION_MOVES = {"explosion", "selfdestruct", "mindblown", "mistyexplosion"}
PARALYSIS_ELECTRIC_MOVES = {"thunderwave"}

ABILITY_FLAG_IMMUNITIES: Dict[str, str] = {
    "soundproof": "sound",
    "bulletproof": "bullet",
    "windrider": "wind",
    "overcoat": "powder",
}

ABILITY_TYPE_IMMUNITIES: Dict[str, str] = {
    "levitate": "GROUND",
    "eartheater": "GROUND",
    "flashfire": "FIRE",
    "wellbakedbody": "FIRE",
    "waterabsorb": "WATER",
    "stormdrain": "WATER",
    "dryskin": "WATER",
    "voltabsorb": "ELECTRIC",
    "lightningrod": "ELECTRIC",
    "motordrive": "ELECTRIC",
    "sapsipper": "GRASS",
}

ABILITY_TYPE_RESISTANCES: Dict[str, Dict[str, float]] = {
    "thickfat": {"FIRE": 0.5, "ICE": 0.5},
    "heatproof": {"FIRE": 0.5},
    "purifyingsalt": {"GHOST": 0.5},
    "fluffy": {"FIRE": 2.0},
}

ABILITY_NOTES: Dict[str, str] = {
    "levitate": "miễn nhiễm đòn GROUND",
    "eartheater": "miễn nhiễm & hồi HP khi dính GROUND",
    "flashfire": "miễn nhiễm đòn FIRE & tăng lực FIRE",
    "wellbakedbody": "miễn nhiễm FIRE & tăng Def",
    "waterabsorb": "miễn nhiễm & hồi HP khi dính WATER",
    "stormdrain": "miễn nhiễm WATER & tăng SpA",
    "dryskin": "miễn nhiễm WATER (yếu FIRE x1.25)",
    "voltabsorb": "miễn nhiễm & hồi HP khi dính ELECTRIC",
    "lightningrod": "miễn nhiễm ELECTRIC & tăng SpA",
    "motordrive": "miễn nhiễm ELECTRIC & tăng Speed",
    "sapsipper": "miễn nhiễm GRASS & tăng Atk",
    "goodasgold": "miễn nhiễm chiêu trạng thái",
    "thickfat": "giảm 50% sát thương FIRE & ICE",
    "heatproof": "giảm 50% sát thương FIRE",
    "purifyingsalt": "miễn nhiễm trạng thái xấu & kháng GHOST 50%",
    "fluffy": "giảm 50% đòn tiếp xúc, yếu FIRE x2",
    "intimidate": "giảm Atk địch khi ra sân",
    "regenerator": "hồi 33% HP khi rút về",
    "unaware": "bỏ qua boost chỉ số của địch",
    "multiscale": "giảm 50% sát thương khi đầy HP",
    "disguise": "chặn đòn đánh đầu tiên",
    "sturdy": "không bị OHKO khi đầy HP",
    "prankster": "chiêu trạng thái +1 ưu tiên",
    "speedboost": "tăng Speed cuối mỗi lượt",
    "magicbounce": "phản lại chiêu trạng thái/bẫy",
    "magicguard": "miễn sát thương gián tiếp (bẫy/độc/bỏng)",
    "roughskin": "gây sát thương khi bị đánh tiếp xúc",
    "ironbarbs": "gây sát thương khi bị đánh tiếp xúc",
    "protean": "đổi hệ theo chiêu dùng",
    "libero": "đổi hệ theo chiêu dùng",
    "moldbreaker": "xuyên Ability phòng thủ địch",
    "teravolt": "xuyên Ability phòng thủ địch",
    "turboblaze": "xuyên Ability phòng thủ địch",
    "soundproof": "miễn nhiễm đòn âm thanh",
    "bulletproof": "miễn nhiễm đòn đạn/bom",
    "windrider": "miễn nhiễm đòn gió & tăng Atk",
    "overcoat": "miễn nhiễm chiêu bột & thời tiết",
    "damp": "chặn đòn tự nổ",
    "wonderguard": "chỉ trúng đòn siêu hiệu quả",
    "limber": "miễn nhiễm tê liệt (PAR)",
    "waterveil": "miễn nhiễm bỏng (BRN)",
    "waterbubble": "x2 đòn WATER, giảm 50% FIRE, miễn nhiễm BRN",
    "immunity": "miễn nhiễm độc (PSN/TOX)",
    "pastelveil": "miễn nhiễm độc (PSN/TOX)",
    "insomnia": "miễn nhiễm ngủ (SLP)",
    "vitalspirit": "miễn nhiễm ngủ (SLP)",
    "sweetveil": "miễn nhiễm ngủ (SLP)",
    "comatose": "miễn nhiễm trạng thái xấu khác",
    "corrosion": "gây độc xuyên thép & độc",
    "thermalexchange": "tăng Atk khi dính FIRE, miễn nhiễm BRN",
    "hugepower": "x2 Atk vật lý",
    "purepower": "x2 Atk vật lý",
    "technician": "x1.5 lực đòn BP <= 60",
    "toughclaws": "x1.3 lực đòn tiếp xúc",
    "sharpness": "x1.5 lực đòn chém",
    "sheerforce": "x1.3 lực đòn có hiệu ứng phụ",
    "adaptability": "STAB tăng từ x1.5 lên x2",
    "shadowshield": "giảm 50% sát thương khi đầy HP",
}

_EXCLUDED_TYPES = {"THREE_QUESTION_MARKS", "STELLAR"}

_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "showdown"

ITEM_NOTES: Dict[str, str] = {
    "choicescarf": "x1.5 Speed, khóa 1 chiêu đầu tiên",
    "choiceband": "x1.5 Atk, khóa 1 chiêu đầu tiên",
    "choicespecs": "x1.5 SpA, khóa 1 chiêu đầu tiên",
    "leftovers": "hồi 1/16 HP mỗi cuối lượt",
    "lifeorb": "tăng 30% sát thương đòn đánh, mất 10% HP",
    "focussash": "sống sót còn 1 HP khi đầy HP",
    "assaultvest": "x1.5 SpD, không dùng được chiêu trạng thái",
    "eviolite": "x1.5 Def & SpD nếu chưa tiến hóa tối đa",
    "heavydutyboots": "miễn sát thương & hiệu ứng bẫy khi ra sân",
    "rockyhelmet": "gây 1/6 HP sát thương khi bị đánh tiếp xúc",
    "airballoon": "miễn nhiễm đòn GROUND cho tới khi bị trúng đòn",
    "sitrusberry": "hồi 25% HP khi tụt xuống <= 50% HP",
    "lumberry": "tự giải trạng thái xấu 1 lần",
    "blacksludge": "hồi 1/16 HP cho hệ POISON (hệ khác mất HP)",
    "expertbelt": "tăng 20% sát thương đòn siêu hiệu quả",
    "weaknesspolicy": "+2 Atk/SpA khi trúng đòn siêu hiệu quả",
    "boosterenergy": "kích hoạt Protosynthesis / Quark Drive ngay",
    "ironball": "giảm 50% Speed và ép tiếp đất (mất miễn nhiễm GROUND)",
    "flameorb": "tự gây bỏng cuối lượt",
    "toxicorb": "tự gây độc nặng cuối lượt",
    "lightclay": "kéo dài Reflect / Light Screen lên 8 lượt",
    "redcard": "ép địch đổi Pokémon khi bị đánh trúng",
    "ejectbutton": "tự đổi Pokémon về khi bị đánh trúng",
}

ITEM_SPEED_MULT: Dict[str, float] = {
    "choicescarf": 1.5,
    "ironball": 0.5,
}

ITEM_TYPE_IMMUNITIES: Dict[str, str] = {
    "airballoon": "GROUND",
}

GROUNDING_ITEMS = {"ironball"}


@functools.lru_cache(maxsize=4)
def _load_text_db(kind: str) -> Dict[str, Dict[str, str]]:
    """Load exported Showdown text JSON (`abilities` or `items`), returning {} on missing/bad file."""
    path = _DATA_DIR / f"{kind}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _truncate(text: str, max_len: int = 110) -> str:
    clean = " ".join(str(text).split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def known_item(mon: Optional[Pokemon]) -> str:
    """Return normalized item ID if revealed/present, else empty string."""
    if mon is None:
        return ""
    nid = _norm_id(getattr(mon, "item", None))
    if not nid or nid == "unknownitem":
        return ""
    return nid


def describe_ability(ability_id: Optional[str]) -> str:
    """Return Vietnamese note if available, else truncated Showdown shortDesc, else ''."""
    aid = _norm_id(ability_id)
    if not aid:
        return ""
    if aid in ABILITY_NOTES:
        return ABILITY_NOTES[aid]
    entry = _load_text_db("abilities").get(aid)
    if isinstance(entry, dict) and entry.get("shortDesc"):
        return _truncate(entry["shortDesc"])
    return ""


def describe_item(item_id: Optional[str]) -> str:
    """Return Vietnamese note if available, else truncated Showdown shortDesc, else ''."""
    iid = _norm_id(item_id)
    if not iid or iid == "unknownitem":
        return ""
    if iid in ITEM_NOTES:
        return ITEM_NOTES[iid]
    entry = _load_text_db("items").get(iid)
    if isinstance(entry, dict) and entry.get("shortDesc"):
        return _truncate(entry["shortDesc"])
    return ""


def effective_move_multiplier(
    move: Move,
    attacker: Optional[Pokemon],
    defender: Optional[Pokemon],
) -> Tuple[float, str]:
    """Compute effective multiplier & Vietnamese warning considering type chart, Items, and Abilities."""
    if defender is None:
        return (1.0, "")

    ignores_ability = (attacker is not None) and (_norm_id(attacker.ability) in MOLD_BREAKER_ABILITIES)
    atk_ab = _norm_id(attacker.ability) if attacker is not None else ""
    def_ab = _norm_id(defender.ability)
    def_item = known_item(defender)
    is_grounded = def_item in GROUNDING_ITEMS
    poss = [_norm_id(a) for a in (defender.possible_abilities or []) if a] if not def_ab else []
    flags = set(getattr(move, "flags", None) or ())
    mtype = move.type.name.upper() if move.type else ""
    def_types = {t.name.upper() for t in (defender.types or []) if t is not None}

    if move.category == MoveCategory.STATUS:
        target_obj = getattr(move, "target", None)
        target_name = getattr(target_obj, "name", "") if target_obj is not None else ""
        targets_foe = target_name not in {"SELF", "ALLY_SIDE", "FOE_SIDE", "ALL", "ALLY_TEAM", "ALLIES"}
        is_reflectable = ("reflectable" in flags) or (getattr(move, "status", None) is not None) or (
            getattr(move, "side_condition", None) is not None
        )

        if not ignores_ability:
            if targets_foe and def_ab == "goodasgold":
                return (0.0, "MIỄN NHIỄM DO ABILITY (goodasgold)")
            if is_reflectable and def_ab == "magicbounce":
                return (1.0, "CẨN THẬN: địch có magicbounce (phản chiêu trạng thái)")
            if targets_foe and "goodasgold" in poss:
                return (1.0, "CẨN THẬN: địch có thể có goodasgold")
            if is_reflectable and "magicbounce" in poss:
                return (1.0, "CẨN THẬN: địch có thể có magicbounce")

        if targets_foe and atk_ab == "prankster" and "DARK" in def_types:
            return (0.0, "MIỄN NHIỄM (địch hệ DARK chặn Prankster)")

        if targets_foe and "powder" in flags:
            if "GRASS" in def_types:
                return (0.0, "MIỄN NHIỄM (chiêu bột vô hiệu với hệ GRASS)")
            if def_item == "safetygoggles":
                return (0.0, "MIỄN NHIỄM DO ITEM (safetygoggles)")
            if not ignores_ability and def_ab == "overcoat":
                return (0.0, "MIỄN NHIỄM DO ABILITY (overcoat)")

        if targets_foe and "sound" in flags and not ignores_ability and def_ab == "soundproof":
            return (0.0, "MIỄN NHIỄM DO ABILITY (soundproof)")

        if move.id == "leechseed" and "GRASS" in def_types:
            return (0.0, "MIỄN NHIỄM (địch hệ GRASS)")

        mv_status = getattr(move, "status", None)
        if targets_foe and mv_status is not None:
            if getattr(defender, "status", None) is not None:
                return (0.0, f"MIỄN NHIỄM (địch đã bị {defender.status.name})")
            if not ignores_ability and def_ab in ("purifyingsalt", "comatose"):
                return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")

            if mv_status == Status.PAR:
                if "ELECTRIC" in def_types:
                    return (0.0, "MIỄN NHIỄM (địch hệ ELECTRIC miễn PAR)")
                if move.id in PARALYSIS_ELECTRIC_MOVES:
                    if "GROUND" in def_types:
                        return (0.0, "MIỄN NHIỄM (địch hệ GROUND)")
                    if not ignores_ability and def_ab in ("voltabsorb", "lightningrod", "motordrive"):
                        return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
                if not ignores_ability and def_ab == "limber":
                    return (0.0, "MIỄN NHIỄM DO ABILITY (limber)")
            elif mv_status == Status.BRN:
                if "FIRE" in def_types:
                    return (0.0, "MIỄN NHIỄM (địch hệ FIRE miễn BRN)")
                if not ignores_ability and def_ab in ("waterveil", "waterbubble", "thermalexchange"):
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            elif mv_status in (Status.PSN, Status.TOX):
                if atk_ab != "corrosion" and ("POISON" in def_types or "STEEL" in def_types):
                    return (0.0, "MIỄN NHIỄM (hệ POISON/STEEL miễn độc)")
                if not ignores_ability and def_ab in ("immunity", "pastelveil"):
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            elif mv_status == Status.SLP:
                if not ignores_ability and def_ab in ("insomnia", "vitalspirit", "sweetveil"):
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")

        return (1.0, "")

    mult = float(defender.damage_multiplier(move))
    if mult == 0.0:
        return (0.0, "MIỄN NHIỄM")

    if not (is_grounded and mtype == "GROUND"):
        if ITEM_TYPE_IMMUNITIES.get(def_item) == mtype:
            return (0.0, f"MIỄN NHIỄM DO ITEM ({def_item})")

    if not ignores_ability:
        if def_ab:
            if ABILITY_TYPE_IMMUNITIES.get(def_ab) == mtype and not (is_grounded and mtype == "GROUND"):
                return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            for ab_name, req_flag in ABILITY_FLAG_IMMUNITIES.items():
                if def_ab == ab_name and req_flag in flags:
                    return (0.0, f"MIỄN NHIỄM DO ABILITY ({def_ab})")
            if def_ab == "damp" and move.id in EXPLOSION_MOVES:
                return (0.0, "MIỄN NHIỄM DO ABILITY (damp)")
            if def_ab == "wonderguard" and mult < 2.0:
                return (0.0, "MIỄN NHIỄM DO ABILITY (wonderguard)")
            if def_ab in ABILITY_TYPE_RESISTANCES and mtype in ABILITY_TYPE_RESISTANCES[def_ab]:
                mult *= ABILITY_TYPE_RESISTANCES[def_ab][mtype]
                return (mult, f"Hiệu quả x{mult:g} (Ability {def_ab})")
        else:
            imm_ab = next(
                (
                    a
                    for a in poss
                    if ABILITY_TYPE_IMMUNITIES.get(a) == mtype and not (is_grounded and mtype == "GROUND")
                ),
                None,
            )
            if imm_ab:
                return (
                    mult,
                    f"Hiệu quả x{mult:g} | CẨN THẬN: địch có thể có {imm_ab} (miễn nhiễm {mtype})",
                )
            res_ab = next((a for a in poss if mtype in ABILITY_TYPE_RESISTANCES.get(a, {})), None)
            if res_ab:
                return (mult, f"Hiệu quả x{mult:g} | CẨN THẬN: địch có thể có {res_ab}")

    if is_grounded and mtype == "GROUND":
        return (mult, f"Hiệu quả x{mult:g} với địch (tiếp đất do {def_item})")
    return (mult, f"Hiệu quả x{mult:g} với địch")


def fmt_move_effects(mv: Move) -> str:
    """Format static Move mechanics (priority, boosts, status, heal, hazards, switch) in Vietnamese."""
    tags: List[str] = []
    if mv.priority:
        tags.append(f"Ưu tiên {mv.priority:+d}")
    if getattr(mv, "is_protect_move", False):
        tags.append("Chặn đòn lượt này")

    boost_dict: Dict[str, int] = {}
    for src in (getattr(mv, "boosts", None), getattr(mv, "self_boost", None)):
        if isinstance(src, dict):
            for k, v in src.items():
                if v and k not in boost_dict:
                    boost_dict[k] = int(v)
    if boost_dict:
        tags.append("Boost " + " ".join(f"{k}{v:+d}" for k, v in boost_dict.items()))

    if getattr(mv, "status", None):
        tags.append(f"Gây {mv.status.name}")
    if getattr(mv, "heal", 0):
        tags.append(f"Hồi {int(round(float(mv.heal) * 100))}% HP")
    if getattr(mv, "drain", 0):
        tags.append(f"Hút {int(round(float(mv.drain) * 100))}% sát thương")
    if getattr(mv, "recoil", 0):
        tags.append(f"Giật {int(round(float(mv.recoil) * 100))}%")
    if getattr(mv, "side_condition", None):
        tags.append(f"Đặt {mv.side_condition.name}")
    if getattr(mv, "weather", None):
        tags.append(f"Thời tiết {mv.weather.name}")
    if getattr(mv, "terrain", None):
        tags.append(f"Sân {mv.terrain.name}")
    if getattr(mv, "self_switch", False):
        tags.append("Tự đổi sau khi đánh")
    if getattr(mv, "force_switch", False):
        tags.append("Ép địch đổi")

    return ", ".join(tags)


def fmt_stats_brief(mon: Pokemon, is_own: bool = True) -> str:
    """Format compact Atk/Def/SpA/SpD/Spe line using real stats when available or base_stats."""
    stats = mon.stats or {}
    keys = ("atk", "def", "spa", "spd", "spe")
    if is_own and all(stats.get(k) is not None for k in keys):
        return (
            f"Stats Atk {stats['atk']}/Def {stats['def']}/SpA {stats['spa']}/"
            f"SpD {stats['spd']}/Spe {stats['spe']}"
        )
    bs = mon.base_stats or {}
    prefix = f"Lv.{mon.level} " if getattr(mon, "level", None) else ""
    return (
        f"{prefix}Base Atk {bs.get('atk', '?')}/Def {bs.get('def', '?')}/"
        f"SpA {bs.get('spa', '?')}/SpD {bs.get('spd', '?')}/Spe {bs.get('spe', '?')}"
    )


def _stage_mult(stage: int) -> float:
    return (2.0 + stage) / 2.0 if stage >= 0 else 2.0 / (2.0 - stage)


def compare_speed(me: Pokemon, opp: Optional[Pokemon]) -> str:
    """Compare relative speed advantage between own and opponent active Pokémon, including items."""
    if opp is None:
        return ""
    me_base = int((me.base_stats or {}).get("spe") or 0)
    opp_base = int((opp.base_stats or {}).get("spe") or 0)
    if not me_base or not opp_base:
        return ""

    me_eff = me_base * _stage_mult(int((me.boosts or {}).get("spe") or 0))
    opp_eff = opp_base * _stage_mult(int((opp.boosts or {}).get("spe") or 0))
    if me.status == Status.PAR:
        me_eff *= 0.5
    if opp.status == Status.PAR:
        opp_eff *= 0.5

    me_item = known_item(me)
    opp_item = known_item(opp)
    me_item_mult = ITEM_SPEED_MULT.get(me_item, 1.0)
    opp_item_mult = ITEM_SPEED_MULT.get(opp_item, 1.0)
    me_eff *= me_item_mult
    opp_eff *= opp_item_mult

    item_notes: List[str] = []
    if me_item_mult != 1.0:
        item_notes.append(f"Ta: {me_item} x{me_item_mult:g}")
    if opp_item_mult != 1.0:
        item_notes.append(f"Địch: {opp_item} x{opp_item_mult:g}")
    item_suffix = f" | Item: {', '.join(item_notes)}" if item_notes else ""

    if me_eff > opp_eff * 1.05:
        return f"Tốc độ: Ta có lợi thế (Base Spe {me_base} vs {opp_base}){item_suffix}"
    if opp_eff > me_eff * 1.05:
        return f"Tốc độ: Địch có lợi thế (Base Spe {me_base} vs {opp_base}){item_suffix}"
    return f"Tốc độ: Ngang nhau (Base Spe {me_base} vs {opp_base}){item_suffix}"


def defensive_risk(defender: Pokemon, attacker: Optional[Pokemon]) -> str:
    """Evaluate worst defensive type multiplier of defender against attacker's types, Items & Abilities."""
    if attacker is None:
        return ""
    def_ab = _norm_id(defender.ability)
    def_item = known_item(defender)
    is_grounded = def_item in GROUNDING_ITEMS
    ignores = _norm_id(attacker.ability) in MOLD_BREAKER_ABILITIES
    mults: List[float] = []
    for t in attacker.types or []:
        if t is None:
            continue
        m = float(defender.damage_multiplier(t))
        tname = t.name.upper()
        if m > 0.0:
            if not (is_grounded and tname == "GROUND") and ITEM_TYPE_IMMUNITIES.get(def_item) == tname:
                m = 0.0
            elif not ignores and def_ab:
                if ABILITY_TYPE_IMMUNITIES.get(def_ab) == tname and not (is_grounded and tname == "GROUND"):
                    m = 0.0
                elif tname in ABILITY_TYPE_RESISTANCES.get(def_ab, {}):
                    m *= ABILITY_TYPE_RESISTANCES[def_ab][tname]
        mults.append(m)
    if not mults:
        return ""
    max_m = max(mults)
    if max_m >= 2.0:
        return f"yếu x{max_m:g}"
    if max_m == 0.0:
        return "miễn nhiễm x0"
    if max_m < 1.0:
        return f"kháng x{max_m:g}"
    return "x1"


def best_move_summary(mon: Pokemon, opp: Optional[Pokemon]) -> str:
    """Summarize the strongest damaging move a bench Pokémon has against the active opponent."""
    if opp is None or not mon.moves:
        return ""
    best_score = -1.0
    best_mv: Optional[Move] = None
    best_mult = 1.0
    best_stab = False
    for mv in mon.moves.values():
        if mv.category == MoveCategory.STATUS or (mv.base_power or 0) <= 0:
            continue
        mult, _ = effective_move_multiplier(mv, mon, opp)
        stab = mv.type in (mon.types or [])
        score = float(mv.base_power) * mult * (1.5 if stab else 1.0)
        if score > best_score:
            best_score = score
            best_mv = mv
            best_mult = mult
            best_stab = stab

    if best_mv is None or best_score <= 0.0:
        return "không có chiêu hiệu quả"
    stab_txt = " STAB" if best_stab else ""
    return f"đánh tốt nhất: {best_mv.id} (x{best_mult:g}{stab_txt})"


def summarize_pokemon_profile(species: str, gen: int = 9) -> str:
    """Reusable static Pokédex profile for future AI Team Builder & battle inspection."""
    sp_id = _norm_id(species)
    pokedex = GenData.from_gen(gen).pokedex
    entry: Optional[Dict[str, Any]] = pokedex.get(sp_id)
    if entry is None:
        return f"Không tìm thấy dữ liệu Pokédex cho '{species}'."

    mon = Pokemon(gen=gen, species=sp_id)
    types_str = "/".join(t.name for t in (mon.types or []) if t is not None) or "?"
    bs = mon.base_stats or {}
    stats_str = (
        f"HP {bs.get('hp', '?')}/Atk {bs.get('atk', '?')}/Def {bs.get('def', '?')}/"
        f"SpA {bs.get('spa', '?')}/SpD {bs.get('spd', '?')}/Spe {bs.get('spe', '?')}"
    )

    ab_entries = entry.get("abilities") or {}
    ab_parts: List[str] = []
    for ab_name in ab_entries.values():
        ab_id = _norm_id(str(ab_name))
        note = describe_ability(ab_id)
        ab_parts.append(f"{ab_name} ({note})" if note else str(ab_name))

    weak: List[str] = []
    resist: List[str] = []
    for pt in PokemonType:
        if pt.name in _EXCLUDED_TYPES:
            continue
        try:
            m = float(mon.damage_multiplier(pt))
        except Exception:
            continue
        if m >= 2.0:
            weak.append(f"{pt.name} x{m:g}")
        elif m == 0.0:
            resist.append(f"{pt.name} x0")
        elif m < 1.0:
            resist.append(f"{pt.name} x{m:g}")

    lines = [
        f"{entry.get('name', species)} ({types_str})",
        f"Base Stats: {stats_str}",
        f"Ability: {', '.join(ab_parts) or 'Không rõ'}",
        f"Điểm yếu: {', '.join(weak) or 'Không'}",
        f"Kháng/Miễn nhiễm: {', '.join(resist) or 'Không'}",
    ]
    return "\n".join(lines)

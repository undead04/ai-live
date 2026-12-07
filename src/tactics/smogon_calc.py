"""Persistent Node.js bridge to Pokémon Showdown's official @smogon/calc library."""

import atexit
import json
import os
from pathlib import Path
import subprocess
import threading
from typing import Any, Dict, Optional, Tuple
from poke_env.battle.abstract_battle import AbstractBattle
from poke_env.battle.effect import Effect
from poke_env.battle.field import Field
from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.side_condition import SideCondition
from poke_env.battle.weather import Weather

from src.pokedex_knowledge import _norm_id, known_item

_WORKER_PATH = Path(__file__).resolve().parent.parent.parent / "tools" / "smogon_calc" / "calc_worker.mjs"

_WEATHER_MAP: Dict[Weather, str] = {
    Weather.SUNNYDAY: "Sun",
    Weather.DESOLATELAND: "Harsh Sunshine",
    Weather.RAINDANCE: "Rain",
    Weather.PRIMORDIALSEA: "Heavy Rain",
    Weather.SANDSTORM: "Sand",
    Weather.SNOWSCAPE: "Snow",
    Weather.HAIL: "Hail",
}

_TERRAIN_MAP: Dict[Field, str] = {
    Field.ELECTRIC_TERRAIN: "Electric",
    Field.GRASSY_TERRAIN: "Grassy",
    Field.PSYCHIC_TERRAIN: "Psychic",
    Field.MISTY_TERRAIN: "Misty",
}


class SmogonCalcClient:
    """Thread-safe persistent stdio NDJSON client for tools/smogon_calc/calc_worker.mjs."""

    def __init__(self, worker_path: Path = _WORKER_PATH) -> None:
        self.worker_path = worker_path
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._disabled = False

    def _ensure_proc_unlocked(self) -> Optional[subprocess.Popen[str]]:
        if self._disabled or os.getenv("DISABLE_SMOGON_CALC") == "1":
            return None
        if not self.worker_path.is_file():
            self._disabled = True
            return None
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        kwargs: Dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "bufsize": 1,
        }
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        try:
            self._proc = subprocess.Popen(["node", str(self.worker_path)], **kwargs)
            return self._proc
        except OSError:
            self._disabled = True
            self._proc = None
            return None

    def query(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Send one calculation request to the Node worker and parse the JSON response."""
        line_out = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._lock:
            for attempt in range(2):
                proc = self._ensure_proc_unlocked()
                if proc is None or proc.stdin is None or proc.stdout is None:
                    return None
                try:
                    proc.stdin.write(line_out)
                    proc.stdin.flush()
                    resp_line = proc.stdout.readline()
                    if not resp_line:
                        raise BrokenPipeError("smogon_calc worker closed stdout")
                    data = json.loads(resp_line)
                    return data if isinstance(data, dict) else None
                except (BrokenPipeError, OSError, ValueError):
                    self._close_unlocked()
                    if attempt == 1:
                        return None
        return None

    def _close_unlocked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def close(self) -> None:
        with self._lock:
            self._close_unlocked()


_SHARED_CLIENT = SmogonCalcClient()
atexit.register(_SHARED_CLIENT.close)


def _mon_hp_pct(mon: Pokemon) -> float:
    if getattr(mon, "fainted", False):
        return 0.0
    frac = getattr(mon, "current_hp_fraction", None)
    if frac is not None:
        return max(0.0, min(100.0, float(frac) * 100.0))
    cur = getattr(mon, "current_hp", None)
    mx = getattr(mon, "max_hp", None)
    if cur is not None and mx:
        return max(0.0, min(100.0, float(cur) * 100.0 / float(mx)))
    return 100.0


def _build_mon_spec(
    mon: Pokemon,
    *,
    species_override: str = "",
    ability_override: str = "",
    base_override: Optional[Dict[str, Any]] = None,
    force_tera: bool = False,
    ignore_item: bool = False,
) -> Dict[str, Any]:
    species = species_override or _norm_id(getattr(mon, "species", ""))
    spec: Dict[str, Any] = {
        "species": species,
        "level": int(getattr(mon, "level", None) or 80),
        "hp_pct": _mon_hp_pct(mon),
    }
    if base_override:
        spec["base_stats"] = {
            k: int(v) for k, v in base_override.items() if k in ("hp", "atk", "def", "spa", "spd", "spe")
        }
    ab = ability_override or _norm_id(getattr(mon, "ability", None))
    if ab:
        spec["ability"] = ab
    if not ignore_item:
        item = known_item(mon)
        if item:
            spec["item"] = item
    status = getattr(mon, "status", None)
    if status is not None and getattr(status, "name", None):
        spec["status"] = status.name.lower()
    boosts = {
        k: int(v)
        for k, v in (getattr(mon, "boosts", None) or {}).items()
        if k in ("atk", "def", "spa", "spd", "spe") and v
    }
    if boosts:
        spec["boosts"] = boosts

    is_tera = force_tera or bool(
        getattr(mon, "is_terastallized", False) or getattr(mon, "terastallized", False)
    )
    if is_tera:
        t_type = getattr(mon, "tera_type", None) or getattr(mon, "_terastallized_type", None)
        if t_type is not None and getattr(t_type, "name", None):
            spec["tera_type"] = t_type.name
    return spec


def _build_field_spec(
    battle: Optional[AbstractBattle],
    *,
    defender_is_own: bool,
    breaks_screens: bool = False,
    defender: Optional[Pokemon] = None,
) -> Dict[str, Any]:
    field: Dict[str, Any] = {}
    def_seeded = bool(
        defender is not None
        and Effect.LEECH_SEED in (getattr(defender, "effects", None) or {})
    )
    if battle is None:
        if def_seeded:
            field["defenderSide"] = {"isSeeded": True}
        return field
    weathers = set(getattr(battle, "weather", None) or ())
    for w, w_name in _WEATHER_MAP.items():
        if w in weathers:
            field["weather"] = w_name
            break

    fields = set(getattr(battle, "fields", None) or ())
    for f, f_name in _TERRAIN_MAP.items():
        if f in fields:
            field["terrain"] = f_name
            break
    if Field.GRAVITY in fields:
        field["isGravity"] = True

    own_scs = (
        getattr(battle, "side_conditions", None)
        if not defender_is_own
        else getattr(battle, "opponent_side_conditions", None)
    ) or {}
    if SideCondition.TAILWIND in own_scs:
        field["attackerSide"] = {"isTailwind": True}

    scs = (
        getattr(battle, "side_conditions", None)
        if defender_is_own
        else getattr(battle, "opponent_side_conditions", None)
    ) or {}
    if (scs and not breaks_screens) or def_seeded:
        def_side: Dict[str, Any] = {}
        if scs and not breaks_screens:
            if SideCondition.REFLECT in scs:
                def_side["isReflect"] = True
            if SideCondition.LIGHT_SCREEN in scs:
                def_side["isLightScreen"] = True
            if SideCondition.AURORA_VEIL in scs:
                def_side["isAuroraVeil"] = True
        if scs and SideCondition.TAILWIND in scs:
            def_side["isTailwind"] = True
        if def_seeded:
            def_side["isSeeded"] = True
        if def_side:
            field["defenderSide"] = def_side
    elif scs and SideCondition.TAILWIND in scs:
        field["defenderSide"] = {"isTailwind": True}
    return field


def calculate_smogon_damage_detail(
    move: Move,
    attacker: Pokemon,
    defender: Pokemon,
    *,
    battle: Optional[AbstractBattle] = None,
    species_override: str = "",
    ability_override: str = "",
    z_move: bool = False,
    terastallize: bool = False,
    attacker_is_own: bool = True,
) -> Optional[Dict[str, Any]]:
    """Calculate official @smogon/calc damage range, hits, and kochance() details."""
    move_id = _norm_id(getattr(move, "id", ""))
    if not move_id:
        return None
    payload = {
        "gen": 9,
        "attacker": _build_mon_spec(
            attacker,
            species_override=species_override,
            ability_override=ability_override,
            force_tera=terastallize,
        ),
        "defender": _build_mon_spec(defender),
        "move": {"id": move_id, "useZ": bool(z_move)},
        "field": _build_field_spec(
            battle,
            defender_is_own=not attacker_is_own,
            breaks_screens=move_id in ("brickbreak", "psychicfangs", "ragingbull"),
            defender=defender,
        ),
    }
    resp = _SHARED_CLIENT.query(payload)
    if not resp or not resp.get("ok"):
        return None
    try:
        return {
            "min_pct": float(resp["min_pct"]),
            "max_pct": float(resp["max_pct"]),
            "hits": float(resp.get("hits") or 1.0),
            "ko_n": int(resp["ko_n"]) if resp.get("ko_n") is not None else None,
            "ko_chance": float(resp["ko_chance"]) if resp.get("ko_chance") is not None else None,
            "ko_text": str(resp.get("ko_text") or ""),
        }
    except (KeyError, TypeError, ValueError):
        return None


def calculate_smogon_damage(
    move: Move,
    attacker: Pokemon,
    defender: Pokemon,
    *,
    battle: Optional[AbstractBattle] = None,
    species_override: str = "",
    ability_override: str = "",
    z_move: bool = False,
    terastallize: bool = False,
    attacker_is_own: bool = True,
) -> Optional[Tuple[float, float]]:
    """Calculate official @smogon/calc (min_pct, max_pct) or return None if unavailable."""
    detail = calculate_smogon_damage_detail(
        move,
        attacker,
        defender,
        battle=battle,
        species_override=species_override,
        ability_override=ability_override,
        z_move=z_move,
        terastallize=terastallize,
        attacker_is_own=attacker_is_own,
    )
    if detail is None:
        return None
    return (float(detail["min_pct"]), float(detail["max_pct"]))


def calculate_smogon_stats(
    mon: Pokemon,
    *,
    battle: Optional[AbstractBattle] = None,
    own_side: bool = True,
    species_override: str = "",
    ability_override: str = "",
    base_override: Optional[Dict[str, Any]] = None,
    ignore_item: bool = False,
) -> Optional[Tuple[Dict[str, float], Dict[str, float]]]:
    """Compute effective and raw 6-stat dicts via @smogon/calc (including Weather/Terrain/Ability/Item/Tailwind)."""
    if mon is None:
        return None
    payload = {
        "op": "stats",
        "gen": 9,
        "attacker": _build_mon_spec(
            mon,
            species_override=species_override,
            ability_override=ability_override,
            base_override=base_override,
            ignore_item=ignore_item,
        ),
        "field": _build_field_spec(battle, defender_is_own=not own_side),
    }
    resp = _SHARED_CLIENT.query(payload)
    if not resp or not resp.get("ok"):
        return None
    try:
        stats = {k: float(v) for k, v in (resp.get("stats") or {}).items()}
        raw_stats = {k: float(v) for k, v in (resp.get("raw_stats") or {}).items()}
        if "spe" not in stats or "spe" not in raw_stats:
            return None
        return (stats, raw_stats)
    except (TypeError, ValueError):
        return None

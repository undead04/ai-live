"""Pluggable Game Memory Adapter for RPG state reading (with Visual Fallback for unsupported ROMs)."""

from dataclasses import dataclass, field
from typing import Dict, List

from src.emulator import BaseEmulator, PyBoyEmulator

_DIR_MAP: Dict[int, str] = {
    0: "DOWN",
    4: "UP",
    8: "LEFT",
    12: "RIGHT",
}

_GOLD_MAP_NAMES: Dict[str, str] = {
    "24:1": "Route 29",
    "24:4": "New Bark Town",
    "24:5": "Elm's Lab",
    "24:6": "Player's House 1F",
    "24:7": "Player's House 2F",
    "24:8": "Neighbor's House",
    "24:9": "Elm's House",
    "26:1": "Route 30",
    "26:2": "Route 31",
    "26:3": "Cherrygrove City",
    "26:4": "Cherrygrove PokeCenter",
    "26:5": "Cherrygrove Mart",
    "26:6": "Guide Gent's House",
    "10:1": "Route 32",
    "10:5": "Violet City",
    "10:6": "Violet Gym",
    "10:7": "Violet PokeCenter",
    "10:8": "Violet Mart",
    "10:12": "Sprout Tower 1F",
}

_GEN2_SPECIES_NAMES: Dict[int, str] = {
    1: "Bulbasaur",
    4: "Charmander",
    7: "Squirtle",
    10: "Caterpie",
    13: "Weedle",
    16: "Pidgey",
    19: "Rattata",
    21: "Spearow",
    25: "Pikachu",
    41: "Zubat",
    69: "Bellsprout",
    74: "Geodude",
    92: "Gastly",
    95: "Onix",
    129: "Magikarp",
    152: "Chikorita",
    153: "Bayleef",
    154: "Meganium",
    155: "Cyndaquil",
    156: "Quilava",
    157: "Typhlosion",
    158: "Totodile",
    159: "Croconaw",
    160: "Feraligatr",
    161: "Sentret",
    162: "Furret",
    163: "Hoothoot",
    164: "Noctowl",
    165: "Ledyba",
    167: "Spinarak",
    175: "Togepi",
    179: "Mareep",
    194: "Wooper",
}


@dataclass
class GameStateSnapshot:
    has_ram: bool = False
    ram_ready: bool = False
    game_name: str = "Generic"
    map_id: str = ""
    map_name: str = ""
    x: int = 0
    y: int = 0
    facing: str = ""
    in_battle: bool = False
    battle_kind: str = ""
    money: int = 0
    badges: int = 0
    party_count: int = 0
    party_summary: List[str] = field(default_factory=list)
    needs_heal: bool = False

    def to_prompt_summary(self) -> str:
        if not self.ram_ready:
            return f"Game={self.game_name} (Chưa vào map / chế độ thuần thị giác)"
        battle_txt = f" | ĐANG ĐẤU ({self.battle_kind})" if self.in_battle else ""
        party_txt = ", ".join(self.party_summary[:3]) if self.party_summary else "Chưa có Pokémon"
        heal_txt = " ⚠️CẦN HỒI MÁU" if self.needs_heal else ""
        return (
            f"Map=[{self.map_name} ({self.map_id})] Tọa độ=({self.x},{self.y}) Hướng={self.facing or '?'}"
            f"{battle_txt}\n"
            f"Tiền=${self.money} | Huy hiệu={self.badges} | Đội({self.party_count}): {party_txt}{heal_txt}"
        )


class BaseGameAdapter:
    """Interface for reading structured game state from emulator memory."""

    def read_state(self, emu: BaseEmulator) -> GameStateSnapshot:
        raise NotImplementedError


class GenericVisualAdapter(BaseGameAdapter):
    """Fallback adapter for games without a dedicated WRAM map."""

    def read_state(self, emu: BaseEmulator) -> GameStateSnapshot:
        return GameStateSnapshot(has_ram=False, ram_ready=False, game_name="Visual Fallback")


class PokemonGoldAdapter(BaseGameAdapter):
    """Verified WRAM adapter for Pokémon Gold US (POKEMON_GLD) running in PyBoy."""

    def read_state(self, emu: BaseEmulator) -> GameStateSnapshot:
        if not isinstance(emu, PyBoyEmulator):
            return GameStateSnapshot(has_ram=False, ram_ready=False, game_name="Pokémon Gold")

        mem = emu.pyboy.memory
        map_group = int(mem[0xDA00])
        map_number = int(mem[0xDA01])
        y = int(mem[0xDA02])
        x = int(mem[0xDA03])
        facing = _DIR_MAP.get(int(mem[0xD205]) & 0x0C, "")

        battle_val = int(mem[0xD116])
        in_battle = battle_val in (1, 2)
        battle_kind = "wild" if battle_val == 1 else "trainer" if battle_val == 2 else ""

        money = (int(mem[0xD573]) << 16) | (int(mem[0xD574]) << 8) | int(mem[0xD575])
        badges = int(mem[0xD57C]).bit_count() + int(mem[0xD57D]).bit_count()

        raw_party_cnt = int(mem[0xDA22])
        party_count = max(0, min(6, raw_party_cnt)) if raw_party_cnt <= 6 else 0

        ram_ready = map_group > 0 and map_number > 0 and x < 100 and y < 100
        map_id = f"{map_group}:{map_number}" if ram_ready else ""
        map_name = _GOLD_MAP_NAMES.get(map_id, f"Map {map_id}" if map_id else "")

        party_summary: List[str] = []
        needs_heal = False
        if ram_ready and party_count > 0:
            for idx in range(party_count):
                base = 0xDA2A + idx * 48
                species = int(mem[base])
                level = int(mem[base + 31])
                hp = (int(mem[base + 34]) << 8) | int(mem[base + 35])
                max_hp = (int(mem[base + 36]) << 8) | int(mem[base + 37])
                if species == 0 or max_hp == 0 or max_hp > 999:
                    continue
                sp_name = _GEN2_SPECIES_NAMES.get(species, f"PKMN#{species}")
                party_summary.append(f"{sp_name} Lv{level}({hp}/{max_hp})")
                if hp / max_hp < 0.35:
                    needs_heal = True

        return GameStateSnapshot(
            has_ram=True,
            ram_ready=ram_ready,
            game_name="Pokémon Gold",
            map_id=map_id,
            map_name=map_name,
            x=x,
            y=y,
            facing=facing,
            in_battle=in_battle,
            battle_kind=battle_kind,
            money=money,
            badges=badges,
            party_count=len(party_summary) if party_summary else party_count,
            party_summary=party_summary,
            needs_heal=needs_heal,
        )


def create_game_adapter(rom_path: str, emu: BaseEmulator) -> BaseGameAdapter:
    """Detect ROM header and instantiate the matching RAM adapter or visual fallback."""
    if isinstance(emu, PyBoyEmulator):
        try:
            with open(rom_path, "rb") as f:
                f.seek(0x134)
                header = f.read(16)
            if b"POKEMON_GLD" in header or b"PM_GOLD" in header:
                return PokemonGoldAdapter()
        except OSError:
            pass
    return GenericVisualAdapter()

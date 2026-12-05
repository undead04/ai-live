"""Static battle-mechanics constants used by the tactical engine."""

from typing import Dict
from poke_env.battle.side_condition import SideCondition
from poke_env.battle.status import Status
from poke_env.battle.weather import Weather

_TYPE_BOOST_ITEMS: Dict[str, str] = {
    "silkscarf": "NORMAL",
    "charcoal": "FIRE",
    "mysticwater": "WATER",
    "miracleseed": "GRASS",
    "magnet": "ELECTRIC",
    "nevermeltice": "ICE",
    "blackbelt": "FIGHTING",
    "poisonbarb": "POISON",
    "softsand": "GROUND",
    "sharpbeak": "FLYING",
    "twistedspoon": "PSYCHIC",
    "silverpowder": "BUG",
    "hardstone": "ROCK",
    "spelltag": "GHOST",
    "dragonfang": "DRAGON",
    "blackglasses": "DARK",
    "metalcoat": "STEEL",
    "fairyfeather": "FAIRY",
    "flameplate": "FIRE",
    "splashplate": "WATER",
    "meadowplate": "GRASS",
    "zapplate": "ELECTRIC",
    "icicleplate": "ICE",
    "fistplate": "FIGHTING",
    "toxicplate": "POISON",
    "earthplate": "GROUND",
    "skyplate": "FLYING",
    "mindplate": "PSYCHIC",
    "insectplate": "BUG",
    "stoneplate": "ROCK",
    "spookyplate": "GHOST",
    "dracoplate": "DRAGON",
    "dreadplate": "DARK",
    "ironplate": "STEEL",
    "pixieplate": "FAIRY",
}
_SETUP_MOVES = {
    "swordsdance", "nastyplot", "calmmind", "dragondance", "quiverdance",
    "bulkup", "coil", "shellsmash", "tailglow", "agility", "rockpolish",
    "shiftgear", "victorydance", "tidyup", "clangoroussoul",
}
_HEAL_MOVES = {
    "recover", "roost", "softboiled", "synthesis", "morningsun",
    "moonlight", "slackoff", "shoreup", "milkdrink", "strengthsap",
}
_HAZARD_BY_SC = {
    SideCondition.STEALTH_ROCK: (1, "Stealth Rock đã có sẵn"),
    SideCondition.SPIKES: (3, "Spikes đã tối đa 3 lớp"),
    SideCondition.TOXIC_SPIKES: (2, "Toxic Spikes đã tối đa 2 lớp"),
    SideCondition.STICKY_WEB: (1, "Sticky Web đã có sẵn"),
}
_SCREEN_SCS = {
    SideCondition.REFLECT,
    SideCondition.LIGHT_SCREEN,
    SideCondition.AURORA_VEIL,
}
_SUN_WEATHERS = {Weather.SUNNYDAY, Weather.DESOLATELAND}
_RAIN_WEATHERS = {Weather.RAINDANCE, Weather.PRIMORDIALSEA}
_FIXED_LEVEL_MOVES = {"nightshade", "seismictoss"}
_POWDER_MOVES = frozenset({"spore", "sleeppowder", "stunspore", "poisonpowder"})
_STATUS_MOVE_FALLBACK: Dict[str, Status] = {
    "willowisp": Status.BRN,
    "thunderwave": Status.PAR,
    "glare": Status.PAR,
    "stunspore": Status.PAR,
    "toxic": Status.TOX,
    "poisonpowder": Status.PSN,
    "spore": Status.SLP,
    "sleeppowder": Status.SLP,
    "hypnosis": Status.SLP,
}
_CHOICE_ITEMS = {"choiceband", "choicespecs", "choicescarf"}
_OFFENSE_ITEMS = _CHOICE_ITEMS | {"lifeorb", "boosterenergy"}
_REMOVAL_MOVES = {"defog", "rapidspin", "courtchange", "mortalspin", "tidyup"}
_HAZARD_MOVES = {"stealthrock", "spikes", "toxicspikes", "stickyweb"}
_ANTI_SETUP_STATUS = {
    "haze", "encore", "taunt", "yawn", "roar", "whirlwind",
    "perishsong", "trick", "switcheroo", "topsyturvy", "heartswap",
}
_ANTI_SETUP_DAMAGE = {"clearsmog", "dragontail", "circlethrow", "spectralthief"}
_PIVOT_MOVES = {
    "uturn", "voltswitch", "flipturn", "partingshot",
    "chillyreception", "teleport", "batonpass", "shedtail",
}
_PROTECT_MOVES = {
    "protect", "detect", "kingsshield", "spikyshield",
    "banefulbunker", "obstruct", "silktrap", "burningbulwark",
}
_STALL_PASSIVE_MOVES = _HEAL_MOVES | _PROTECT_MOVES | {"wish", "rest"}

"""Conversion of legal poke-env orders to stable Showdown action labels."""

from typing import Any, Dict, List
from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.player.battle_order import BattleOrder, SingleBattleOrder

def _build_label_map(valid_orders: List[Any]) -> Dict[str, SingleBattleOrder]:
    """Build legal action label map with Move orders before Switch orders (incl. Mega/Z-Move/Tera)."""
    filtered = [
        o
        for o in valid_orders
        if isinstance(o, SingleBattleOrder)
        and isinstance(o.order, (Move, Pokemon))
        and not o.dynamax
    ]
    move_orders = [o for o in filtered if isinstance(o.order, Move)]
    switch_orders = [o for o in filtered if isinstance(o.order, Pokemon)]

    label_map: Dict[str, SingleBattleOrder] = {}
    for order in move_orders + switch_orders:
        if isinstance(order.order, Move):
            suffix = ""
            if getattr(order, "mega", False):
                suffix += "+mega"
            if getattr(order, "z_move", False):
                suffix += "+zmove"
            if getattr(order, "terastallize", False):
                suffix += "+tera"
            label = f"move:{order.order.id}{suffix}"
        else:
            label = f"switch:{order.order.species}"
        if label not in label_map:
            label_map[label] = order
    return label_map

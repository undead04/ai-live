"""2D Spatial Occupancy Map, A* Pathfinder, BFS Frontier Explorer, and ASCII Minimap."""

from collections import deque
import heapq
import json
import os
from typing import Any, Dict, List, Optional, Set, Tuple

from src.game_adapter import GameStateSnapshot

DIR_DELTAS: Dict[str, Tuple[int, int]] = {
    "UP": (0, -1),
    "DOWN": (0, 1),
    "LEFT": (-1, 0),
    "RIGHT": (1, 0),
}
_ORDERED_DIRS = ("DOWN", "LEFT", "RIGHT", "UP")


def _parse_xy(key: str) -> Tuple[int, int]:
    xs, ys = key.split(",")
    return int(xs), int(ys)


def _fmt_xy(x: int, y: int) -> str:
    return f"{x},{y}"


class _MapData:
    def __init__(self, name: str = "") -> None:
        self.name = name
        self.visited: Set[Tuple[int, int]] = set()
        self.walls: Set[Tuple[int, int]] = set()
        self.warps: Dict[str, Dict[str, Any]] = {}


class SpatialNavigator:
    """Maintains persistent 2D tile occupancy maps per map_id and plans A*/BFS paths."""

    def __init__(self, world_map_path: str = "saves/world_map.json") -> None:
        self.world_map_path = world_map_path
        self.maps: Dict[str, _MapData] = {}
        self._recent_entry_warp: Dict[str, Tuple[int, int]] = {}
        self.load()

    def _get_map(self, map_id: str, map_name: str = "") -> _MapData:
        if map_id not in self.maps:
            self.maps[map_id] = _MapData(name=map_name or map_id)
        elif map_name:
            self.maps[map_id].name = map_name
        return self.maps[map_id]

    def load(self) -> None:
        if not self.world_map_path or not os.path.exists(self.world_map_path):
            return
        try:
            with open(self.world_map_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            for mid, info in raw.get("maps", {}).items():
                m = _MapData(name=str(info.get("name") or mid))
                m.visited = {tuple(pt) for pt in info.get("visited", [])}  # type: ignore[misc]
                m.walls = {tuple(pt) for pt in info.get("walls", [])}  # type: ignore[misc]
                m.warps = dict(info.get("warps", {}))
                self.maps[mid] = m
        except Exception:
            pass

    def save(self) -> None:
        if not self.world_map_path:
            return
        parent = os.path.dirname(self.world_map_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload = {
            "maps": {
                mid: {
                    "name": m.name,
                    "visited": sorted([list(pt) for pt in m.visited]),
                    "walls": sorted([list(pt) for pt in m.walls]),
                    "warps": m.warps,
                }
                for mid, m in self.maps.items()
            }
        }
        with open(self.world_map_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def observe_position(self, state: GameStateSnapshot) -> None:
        if not state.ram_ready or not state.map_id:
            return
        m = self._get_map(state.map_id, state.map_name)
        pos = (state.x, state.y)
        m.visited.add(pos)
        m.walls.discard(pos)

    def update_from_step(
        self,
        prev_state: Optional[GameStateSnapshot],
        next_state: GameStateSnapshot,
        direction: Optional[str],
        blocked_by_event: bool = False,
    ) -> str:
        """Update 2D occupancy map after executing a directional step."""
        if not next_state.ram_ready:
            return "noop"
        self.observe_position(next_state)

        if prev_state is None or not prev_state.ram_ready or not direction:
            return "noop"
        dir_u = direction.upper()
        if dir_u not in DIR_DELTAS:
            return "noop"

        if prev_state.map_id != next_state.map_id:
            pm = self._get_map(prev_state.map_id, prev_state.map_name)
            wkey = _fmt_xy(prev_state.x, prev_state.y)
            existing = pm.warps.get(wkey)
            uses = int(existing.get("uses", 0)) + 1 if existing else 1
            pm.warps[wkey] = {
                "to_map": next_state.map_id,
                "to_name": next_state.map_name or next_state.map_id,
                "to_x": next_state.x,
                "to_y": next_state.y,
                "dir": dir_u,
                "uses": uses,
            }
            self._recent_entry_warp[next_state.map_id] = (next_state.x, next_state.y)
            return "warp"

        if blocked_by_event:
            return "event"

        m = self._get_map(next_state.map_id, next_state.map_name)
        if (prev_state.x, prev_state.y) == (next_state.x, next_state.y):
            dx, dy = DIR_DELTAS[dir_u]
            target = (prev_state.x + dx, prev_state.y + dy)
            if target not in m.visited and _fmt_xy(*target) not in m.warps:
                m.walls.add(target)
            return "wall"

        # If player moved 2 tiles in a straight line (e.g., turbo), mark midpoint visited too
        adx = next_state.x - prev_state.x
        ady = next_state.y - prev_state.y
        if abs(adx) == 2 and ady == 0:
            mid = (prev_state.x + adx // 2, prev_state.y)
            m.visited.add(mid)
            m.walls.discard(mid)
        elif abs(ady) == 2 and adx == 0:
            mid = (prev_state.x, prev_state.y + ady // 2)
            m.visited.add(mid)
            m.walls.discard(mid)
        return "moved"

    def get_frontier_tiles(self, map_id: str) -> List[Tuple[int, int]]:
        """Return all unexplored cardinal neighbors adjacent to visited tiles."""
        m = self.maps.get(map_id)
        if m is None:
            return []
        frontiers: Set[Tuple[int, int]] = set()
        for vx, vy in m.visited:
            for dx, dy in DIR_DELTAS.values():
                nb = (vx + dx, vy + dy)
                if nb not in m.visited and nb not in m.walls and _fmt_xy(*nb) not in m.warps:
                    frontiers.add(nb)
        return sorted(frontiers)

    def plan_astar(
        self,
        map_id: str,
        start: Tuple[int, int],
        goal: Tuple[int, int],
        avoid_warps: bool = True,
        max_steps: int = 12,
    ) -> List[str]:
        """Find shortest path on known walkable tiles from start to goal."""
        if start == goal:
            return []
        m = self.maps.get(map_id)
        if m is None:
            return []

        walkable = (m.visited | {start, goal}) - m.walls
        warp_coords = {_parse_xy(k) for k in m.warps}
        recent_entry = self._recent_entry_warp.get(map_id)

        def _h(pt: Tuple[int, int]) -> int:
            return abs(pt[0] - goal[0]) + abs(pt[1] - goal[1])

        open_heap: List[Tuple[int, int, Tuple[int, int]]] = [(_h(start), 0, start)]
        g_score: Dict[Tuple[int, int], int] = {start: 0}
        came_from: Dict[Tuple[int, int], Tuple[Tuple[int, int], str]] = {}

        while open_heap:
            _, cur_g, cur = heapq.heappop(open_heap)
            if cur == goal:
                path: List[str] = []
                node = goal
                while node != start:
                    prev, d = came_from[node]
                    path.append(d)
                    node = prev
                path.reverse()
                return path[:max_steps]

            if cur_g > g_score.get(cur, 10**9):
                continue

            for dname in _ORDERED_DIRS:
                dx, dy = DIR_DELTAS[dname]
                nb = (cur[0] + dx, cur[1] + dy)
                if nb not in walkable:
                    continue
                step_cost = 1
                if avoid_warps and nb != goal and (nb in warp_coords or nb == recent_entry):
                    step_cost = 25
                cand_g = cur_g + step_cost
                if cand_g < g_score.get(nb, 10**9):
                    g_score[nb] = cand_g
                    came_from[nb] = (cur, dname)
                    heapq.heappush(open_heap, (cand_g + _h(nb), cand_g, nb))

        return []

    def plan_explore_frontier(
        self,
        map_id: str,
        start: Tuple[int, int],
        max_steps: int = 6,
    ) -> List[str]:
        """Plan path to nearest unexplored frontier tile, avoiding backtracking onto entry stairs."""
        m = self.maps.get(map_id)
        if m is None:
            return []

        m.visited.add(start)
        warp_coords = {_parse_xy(k) for k in m.warps}
        recent_entry = self._recent_entry_warp.get(map_id)

        # 1. Immediate unexplored neighbors of start
        immediate: List[Tuple[int, str]] = []
        for dname in _ORDERED_DIRS:
            dx, dy = DIR_DELTAS[dname]
            nb = (start[0] + dx, start[1] + dy)
            if nb not in m.visited and nb not in m.walls and nb not in warp_coords:
                dist_entry = (
                    abs(nb[0] - recent_entry[0]) + abs(nb[1] - recent_entry[1])
                    if recent_entry is not None
                    else 0
                )
                immediate.append((-dist_entry, dname))
        if immediate:
            immediate.sort()
            return [immediate[0][1]]

        # 2. BFS over visited tiles to find closest reachable frontier tile
        frontiers = set(self.get_frontier_tiles(map_id))
        if frontiers:
            q: deque[Tuple[Tuple[int, int], int]] = deque([(start, 0)])
            seen: Set[Tuple[int, int]] = {start}
            candidates: List[Tuple[int, int, Tuple[int, int]]] = []
            while q:
                cur, dist = q.popleft()
                for dname in _ORDERED_DIRS:
                    dx, dy = DIR_DELTAS[dname]
                    nb = (cur[0] + dx, cur[1] + dy)
                    if nb in seen or nb in m.walls:
                        continue
                    if nb in frontiers:
                        dist_entry = (
                            abs(nb[0] - recent_entry[0]) + abs(nb[1] - recent_entry[1])
                            if recent_entry is not None
                            else 0
                        )
                        candidates.append((dist + 1, -dist_entry, nb))
                        seen.add(nb)
                        continue
                    if nb in m.visited:
                        if nb in warp_coords and nb != start:
                            continue
                        seen.add(nb)
                        q.append((nb, dist + 1))
            if candidates:
                candidates.sort()
                best_goal = candidates[0][2]
                path = self.plan_astar(map_id, start, best_goal, avoid_warps=True, max_steps=max_steps)
                if path:
                    return path

        # 3. Map fully explored -> go to least-used exit / warp
        return self.plan_goto_exit(map_id, start, prefer_least_used=True)

    def plan_goto_exit(
        self,
        map_id: str,
        start: Tuple[int, int],
        target_hint: str = "",
        prefer_least_used: bool = True,
    ) -> List[str]:
        """Plan A* path to a known warp/door and step across it."""
        m = self.maps.get(map_id)
        if m is None or not m.warps:
            return []

        hint_low = (target_hint or "").strip().lower()
        recent_entry = self._recent_entry_warp.get(map_id)

        scored: List[Tuple[int, int, int, Tuple[int, int], str]] = []
        for wkey, info in m.warps.items():
            wx, wy = _parse_xy(wkey)
            to_name = str(info.get("to_name") or info.get("to_map") or "").lower()
            to_map = str(info.get("to_map") or "").lower()
            matches_hint = 0 if (hint_low and (hint_low in to_name or hint_low in to_map)) else 1
            is_recent_entry = 1 if (recent_entry is not None and (wx, wy) == recent_entry) else 0
            uses = int(info.get("uses", 1)) if prefer_least_used else 0
            dist = abs(wx - start[0]) + abs(wy - start[1])
            wdir = str(info.get("dir") or "UP").upper()
            scored.append((matches_hint, is_recent_entry, uses, dist, (wx, wy), wdir))

        scored.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        for _, _, _, _, goal_xy, wdir in scored:
            if start == goal_xy:
                return [wdir]
            path = self.plan_astar(map_id, start, goal_xy, avoid_warps=False, max_steps=11)
            if path:
                path.append(wdir)
                return path[:12]
        return []

    def render_ascii_minimap(self, map_id: str, px: int, py: int, radius: int = 4) -> str:
        """Render a compact (2*radius+1)^2 ASCII grid around (px, py)."""
        m = self.maps.get(map_id)
        if m is None:
            return ""
        frontiers = set(self.get_frontier_tiles(map_id))
        lines: List[str] = []
        for y in range(py - radius, py + radius + 1):
            row_chars: List[str] = []
            for x in range(px - radius, px + radius + 1):
                if (x, y) == (px, py):
                    row_chars.append("@")
                elif _fmt_xy(x, y) in m.warps:
                    row_chars.append("E")
                elif (x, y) in m.walls:
                    row_chars.append("#")
                elif (x, y) in m.visited:
                    row_chars.append(".")
                elif (x, y) in frontiers:
                    row_chars.append("?")
                else:
                    row_chars.append(" ")
            lines.append("".join(row_chars))
        return "\n".join(lines)

    def build_prompt_context(self, state: GameStateSnapshot) -> str:
        """Build concise RPG + 2D Minimap context block for the VLM prompt."""
        if not state.ram_ready or not state.map_id:
            return ""
        self.observe_position(state)
        m = self._get_map(state.map_id, state.map_name)
        frontiers = self.get_frontier_tiles(state.map_id)

        exits_str = ", ".join(
            f"({k})->{info.get('to_name', info.get('to_map', '?'))}"
            for k, info in list(m.warps.items())[:3]
        ) or "(Chưa phát hiện)"

        minimap = self.render_ascii_minimap(state.map_id, state.x, state.y, radius=3)
        return (
            f"{state.to_prompt_summary()}\n"
            f"Lối ra đã biết: {exits_str} | Ô chưa khám phá (?): {len(frontiers)}\n"
            f"Bản đồ 2D (@=bạn, .=đã đi, #=tường, E=cửa, ?=chưa đi):\n{minimap}"
        )

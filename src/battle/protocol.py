"""Showdown protocol parsing and stale/failure event detection."""

import json
from typing import Any, Dict, List, Tuple
from src.pokedex_knowledge import _norm_id

_CANT_REASON_LABELS: Dict[str, str] = {
    "par": "tê liệt",
    "slp": "đang ngủ",
    "frz": "đóng băng",
    "flinch": "bị flinch",
}

def _clean_proto_ident(ident: str) -> str:
    txt = str(ident or "").strip()
    return txt.split(": ", 1)[-1].strip() if ": " in txt else txt

def _extract_protocol_failure_events(
    raw_msgs: Any,
    start_idx: int,
    *,
    player_role: str = "",
) -> Tuple[List[str], int]:
    """Scan newly arrived Showdown _replay_data messages for opponent moves and move failures/immunities/misses."""
    msgs = list(raw_msgs or ())
    total = len(msgs)
    cursor = max(0, min(int(start_idx), total))
    if cursor >= total:
        return ([], total)

    last_move = ""
    last_actor = ""
    for msg in msgs[max(0, cursor - 2) : cursor]:
        parts = [str(p) for p in msg if p is not None]
        if parts and parts[0] == "":
            parts = parts[1:]
        if parts and parts[0] == "move" and len(parts) >= 3:
            last_actor = _clean_proto_ident(parts[1])
            last_move = parts[2].strip()

    role_clean = (player_role or "").strip()
    events: List[str] = []
    for msg in msgs[cursor:]:
        if not msg:
            continue
        parts = [str(p) for p in msg if p is not None]
        if parts and parts[0] == "":
            parts = parts[1:]
        if not parts:
            continue
        tag = parts[0]
        if tag == "move" and len(parts) >= 3:
            raw_ident = parts[1].strip()
            last_actor = _clean_proto_ident(raw_ident)
            last_move = parts[2].strip()
            if role_clean and raw_ident and not raw_ident.startswith(role_clean):
                events.append(f"{last_actor} địch dùng {last_move}.")
        elif tag == "-fail":
            target = _clean_proto_ident(parts[1]) if len(parts) > 1 else ""
            reason = parts[2].strip() if len(parts) > 2 and not parts[2].startswith("[") else ""
            suffix = f" [{reason}]" if reason else ""
            if last_move:
                who = last_actor or target
                events.append(f"Chiêu {last_move} ({who}) thất bại (But it failed!){suffix}!")
            else:
                events.append(f"Chiêu trên {target or 'sân'} thất bại (But it failed!){suffix}!")
        elif tag == "-immune":
            target = _clean_proto_ident(parts[1]) if len(parts) > 1 else "đối thủ"
            if last_move:
                events.append(f"Chiêu {last_move} vô hiệu/miễn nhiễm trước {target} (It doesn't affect...)!")
            else:
                events.append(f"{target} miễn nhiễm với chiêu vừa đánh!")
        elif tag == "-miss":
            actor = _clean_proto_ident(parts[1]) if len(parts) > 1 else (last_actor or "Pokémon")
            if last_move:
                events.append(f"Chiêu {last_move} của {actor} đánh hụt (missed)!")
            else:
                events.append(f"{actor} đánh hụt (missed)!")
        elif tag in ("cant", "-cant"):
            actor = _clean_proto_ident(parts[1]) if len(parts) > 1 else "Pokémon"
            reason = parts[2].strip() if len(parts) > 2 else ""
            reason_lbl = _CANT_REASON_LABELS.get(reason, reason or "bị cản trở")
            events.append(f"{actor} không thể ra chiêu ({reason_lbl})!")

    return (events, total)

def _extract_fatal_server_error(message: str) -> str:
    """Detect fatal Showdown server auth/team/ladder errors from a raw websocket frame."""
    for line in (message or "").splitlines():
        if line.startswith("|nametaken|"):
            return "Đăng nhập Pokémon Showdown thất bại (tên tài khoản không hợp lệ hoặc sai mật khẩu)."
        if line.startswith("|popup|"):
            low = line.lower()
            if any(tok in low for tok in ("team was rejected", "your team", "not allowed", "invalid team", "banned")):
                return "Đội hình cố định bị máy chủ Showdown từ chối do không hợp lệ với thể thức."
            if any(tok in low for tok in ("wrong password", "login", "registered", "throttle", "locked")):
                return "Máy chủ Showdown từ chối xác thực tài khoản hoặc giới hạn tìm trận."
    return ""

def _is_chat_protocol_line(line: str) -> bool:
    """Return True if a Showdown protocol line is a chat message from players."""
    return (line or "").startswith(("|c|", "|c:|", "|chat|"))

def _extract_updatesearch_games(message: str) -> List[str]:
    """Extract active battle room tags from a Showdown |updatesearch|{...} frame."""
    tags: List[str] = []
    for line in (message or "").splitlines():
        if not line.startswith("|updatesearch|"):
            continue
        raw_json = line[len("|updatesearch|") :]
        try:
            payload = json.loads(raw_json)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        games = payload.get("games")
        if isinstance(games, dict):
            for key in games:
                k = str(key or "").strip()
                if k.startswith("battle-") and k not in tags:
                    tags.append(k)
    return tags

def _is_unexpected_opponent_init(
    split_messages: List[List[str]], expected_opponent: str
) -> bool:
    """Return True if battle |player| headers list 2+ players without expected_opponent."""
    exp = _norm_id(expected_opponent)
    if not exp:
        return False
    players: List[str] = []
    for msg in split_messages or ():
        if len(msg) >= 4 and msg[1] == "player":
            name = _norm_id(msg[3])
            if name and name not in players:
                players.append(name)
    return len(players) >= 2 and exp not in players

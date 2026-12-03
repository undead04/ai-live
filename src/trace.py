"""Unified JSONL trace logger for AI agent sessions, turns, and battle outcomes."""

import json
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Optional, TextIO


class AgentTraceLogger:
    """Thread-safe JSONL trace writer; operates as a zero-overhead no-op when path is empty."""

    def __init__(self, path: Optional[str] = None, mode: str = "a") -> None:
        clean = (path or "").strip()
        self._lock = threading.Lock()
        self._fh: Optional[TextIO] = None
        self.path = clean
        if clean:
            target = Path(clean)
            target.parent.mkdir(parents=True, exist_ok=True)
            self._fh = target.open(mode, encoding="utf-8")

    @property
    def enabled(self) -> bool:
        return self._fh is not None

    def _write(self, payload: Dict[str, Any]) -> None:
        if self._fh is None:
            return
        record = dict(payload)
        record.setdefault("ts", round(time.time(), 3))
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._lock:
            if self._fh is not None:
                self._fh.write(line)
                self._fh.flush()

    def log_session_start(
        self,
        episode_id: str,
        game: str,
        opponent: str = "",
        battle_idx: Optional[int] = None,
    ) -> None:
        """Record the start of a battle session."""
        if not self.enabled:
            return
        self._write(
            {
                "event": "session_start",
                "battle_idx": battle_idx,
                "episode_id": episode_id,
                "game": game,
                "opponent": opponent,
            }
        )

    def log_turn(
        self,
        *,
        episode_id: str,
        turn_idx: int,
        obs_text: str,
        legal_actions: List[str],
        decision: Any,
        latency_ms: float,
        battle_idx: Optional[int] = None,
        think_reason: str = "",
        has_team_plan: bool = False,
        needs_replan: bool = False,
        replan_reason: str = "",
    ) -> None:
        """Record a single agent decision turn with RAG context, thinking, team plan, and fallback telemetry."""
        if not self.enabled:
            return
        self._write(
            {
                "event": "turn",
                "battle_idx": battle_idx,
                "episode_id": episode_id,
                "turn_idx": int(turn_idx),
                "obs_chars": len(obs_text),
                "has_scouting": ("SỔ TRINH SÁT ĐỊCH:" in obs_text),
                "legal_actions": list(legal_actions),
                "legal_count": len(legal_actions),
                "action": getattr(decision, "action", ""),
                "used_fallback": bool(getattr(decision, "used_fallback", False)),
                "retry_count": int(getattr(decision, "retry_count", 0) or 0),
                "validation_errors": list(getattr(decision, "validation_errors", []) or []),
                "used_thinking": bool(getattr(decision, "used_thinking", False)),
                "think_reason": str(think_reason or ""),
                "has_team_plan": bool(has_team_plan),
                "needs_replan": bool(needs_replan),
                "replan_reason": str(replan_reason or ""),
                "retrieved_rules": list(getattr(decision, "retrieved_rules", []) or []),
                "latency_ms": round(float(latency_ms), 2),
                "model": getattr(decision, "model", ""),
                "thought": getattr(decision, "thought", ""),
                "subgoal": getattr(decision, "subgoal", ""),
                "lesson": getattr(decision, "lesson", ""),
                "raw_preview": str(getattr(decision, "raw", ""))[:400],
                "obs_preview": obs_text[:600],
            }
        )

    def log_battle_end(
        self,
        *,
        episode_id: str,
        won: bool,
        summary: str,
        turns: int,
        fallbacks: int,
        has_scouting: bool,
        battle_log: str,
        rules_lessons: int,
        pending_lessons: int,
        duration_sec: float,
        battle_idx: Optional[int] = None,
        reflection_lessons: Optional[List[str]] = None,
    ) -> None:
        """Record the end of a battle along with reflection outputs and KB counts."""
        if not self.enabled:
            return
        log_lines = len([ln for ln in (battle_log or "").splitlines() if ln.strip()])
        self._write(
            {
                "event": "battle_end",
                "battle_idx": battle_idx,
                "episode_id": episode_id,
                "won": bool(won),
                "summary": summary,
                "turns": int(turns),
                "fallbacks": int(fallbacks),
                "has_scouting": bool(has_scouting),
                "log_lines": log_lines,
                "battle_log_tail": (battle_log or "")[-1200:],
                "reflection_lessons": list(reflection_lessons or []),
                "rules_lessons": int(rules_lessons),
                "pending_lessons": int(pending_lessons),
                "duration_sec": round(float(duration_sec), 2),
            }
        )

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                try:
                    self._fh.close()
                finally:
                    self._fh = None

"""Lightweight SQLite battle outcome statistics store (wins/losses history)."""

import os
import sqlite3
import threading
import time
from typing import Any, Dict, Optional


class BattleStatsStore:
    """Thread-safe SQLite store recording completed battle outcomes (wins, losses, win rate)."""

    def __init__(self, db_path: str = "saves/knowledge.db") -> None:
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False, timeout=30.0)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=15000")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS battles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    won INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    step INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                """
            )
            self._conn.commit()

    def record_battle(self, topic: str, won: bool, summary: str, step: int = 0) -> None:
        """Persist a single completed battle outcome."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO battles(topic, won, summary, step, created_at) VALUES(?, ?, ?, ?, ?)",
                (topic, 1 if won else 0, summary[:500], int(step), time.time()),
            )
            self._conn.commit()

    def get_battle_stats(self, topic: Optional[str] = None) -> Dict[str, Any]:
        """Return aggregate wins, losses, total, and win_rate."""
        with self._lock:
            if topic:
                row = self._conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(won), 0) FROM battles WHERE LOWER(topic) = LOWER(?)",
                    (topic,),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(won), 0) FROM battles"
                ).fetchone()
        total = int(row[0] or 0) if row else 0
        wins = int(row[1] or 0) if row else 0
        losses = max(0, total - wins)
        win_rate = (wins / total) if total > 0 else 0.0
        return {
            "total": total,
            "wins": wins,
            "losses": losses,
            "win_rate": round(win_rate, 4),
        }

    def count(self) -> int:
        """Return total number of recorded battles."""
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM battles").fetchone()
            return int(row[0] or 0) if row else 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()

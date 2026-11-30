"""Structured 2-part self-learning RAG Knowledge Base: Cause-Effect Rules + Spatial Graph."""

import os
import re
import sqlite3
import threading
import time
from typing import List, Set, Tuple


def _tokenize(text: str) -> Set[str]:
    return {tok for tok in re.findall(r"\w+", text.lower()) if len(tok) >= 2}


def _is_similar(a: str, b: str, threshold: float = 0.65) -> bool:
    ta, tb = _tokenize(a), _tokenize(b)
    if not ta or not tb:
        return a.strip().lower() == b.strip().lower()
    return (len(ta & tb) / len(ta | tb)) >= threshold


_OUTCOME_TAGS = {
    "scene_change": "CẢNH MỚI",
    "blocked": "CHẶN",
    "moved": "HỌC",
}


class SelfLearningKnowledgeBase:
    """Stores confidence-scored cause-effect rules and spatial exit transitions in SQLite FTS5."""

    def __init__(self, db_path: str = "saves/knowledge.db") -> None:
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    location TEXT NOT NULL,
                    situation TEXT NOT NULL,
                    action_seq TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    content TEXT NOT NULL,
                    score REAL NOT NULL DEFAULT 1.0,
                    uses INTEGER NOT NULL DEFAULT 1,
                    step INTEGER NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(location, action_seq, outcome)
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS rules_fts USING fts5(
                    location,
                    situation,
                    content,
                    content='rules',
                    content_rowid='id'
                );

                CREATE TRIGGER IF NOT EXISTS rules_ai AFTER INSERT ON rules BEGIN
                    INSERT INTO rules_fts(rowid, location, situation, content)
                    VALUES (new.id, new.location, new.situation, new.content);
                END;

                CREATE TRIGGER IF NOT EXISTS rules_ad AFTER DELETE ON rules BEGIN
                    INSERT INTO rules_fts(rules_fts, rowid, location, situation, content)
                    VALUES('delete', old.id, old.location, old.situation, old.content);
                END;

                CREATE TRIGGER IF NOT EXISTS rules_au AFTER UPDATE ON rules BEGIN
                    INSERT INTO rules_fts(rules_fts, rowid, location, situation, content)
                    VALUES('delete', old.id, old.location, old.situation, old.content);
                    INSERT INTO rules_fts(rowid, location, situation, content)
                    VALUES (new.id, new.location, new.situation, new.content);
                END;

                CREATE TABLE IF NOT EXISTS transitions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_location TEXT NOT NULL,
                    to_location TEXT NOT NULL,
                    actions TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 1,
                    last_step INTEGER NOT NULL,
                    UNIQUE(from_location, to_location, actions)
                );
                """
            )
            self._conn.commit()

    def record_rule(
        self,
        location: str,
        situation: str,
        actions: List[str],
        outcome: str,
        content: str,
        step: int,
    ) -> bool:
        clean_loc = (location or "Không rõ").strip()
        clean_sit = (situation or "").strip()
        clean_content = (content or "").strip()
        clean_outcome = (outcome or "moved").strip()
        action_seq = ",".join(actions) if actions else "NONE"
        if len(clean_content) < 5:
            return False

        init_score = 2.5 if clean_outcome == "scene_change" else 1.2 if clean_outcome == "blocked" else 1.0
        now = time.time()

        with self._lock:
            existing = self._conn.execute(
                "SELECT id, score, uses FROM rules WHERE location = ? AND action_seq = ? AND outcome = ?",
                (clean_loc, action_seq, clean_outcome),
            ).fetchone()
            if existing is not None:
                row_id, score, uses = existing
                self._conn.execute(
                    "UPDATE rules SET score = ?, uses = ?, step = ?, updated_at = ? WHERE id = ?",
                    (min(10.0, float(score) + 0.4), int(uses) + 1, int(step), now, row_id),
                )
                self._conn.commit()
                return False

            recent_rows = self._conn.execute(
                "SELECT content FROM rules WHERE location = ? AND outcome = ? ORDER BY id DESC LIMIT 30",
                (clean_loc, clean_outcome),
            ).fetchall()
            for (existing_content,) in recent_rows:
                if _is_similar(clean_content, existing_content, threshold=0.65):
                    return False

            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO rules(
                    location, situation, action_seq, outcome, content, score, uses, step, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (clean_loc, clean_sit, action_seq, clean_outcome, clean_content, init_score, int(step), now),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def record_transition(
        self,
        from_location: str,
        to_location: str,
        actions: List[str],
        step: int,
    ) -> bool:
        from_loc = (from_location or "").strip()
        to_loc = (to_location or "").strip()
        if not from_loc or not to_loc or not actions:
            return False
        act_str = ",".join(actions)

        with self._lock:
            existing = self._conn.execute(
                "SELECT id, count FROM transitions WHERE from_location = ? AND to_location = ? AND actions = ?",
                (from_loc, to_loc, act_str),
            ).fetchone()
            if existing is not None:
                row_id, cnt = existing
                self._conn.execute(
                    "UPDATE transitions SET count = ?, last_step = ? WHERE id = ?",
                    (int(cnt) + 1, int(step), row_id),
                )
                self._conn.commit()
                return False

            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO transitions(from_location, to_location, actions, count, last_step)
                VALUES (?, ?, ?, 1, ?)
                """,
                (from_loc, to_loc, act_str, int(step)),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_transitions(self, location: str, limit: int = 2) -> List[str]:
        clean_loc = (location or "").strip()
        if not clean_loc:
            return []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT from_location, to_location, actions, count
                FROM transitions
                WHERE LOWER(from_location) = LOWER(?)
                ORDER BY count DESC, last_step DESC
                LIMIT ?
                """,
                (clean_loc, limit),
            ).fetchall()
        return [
            f"Lối ra [{fl}] --({acts})--> [{tl}] (x{cnt})"
            for fl, tl, acts, cnt in rows
        ]

    def add(self, location: str, content: str, step: int) -> bool:
        """Backward-compatible wrapper storing a general self-learned rule."""
        return self.record_rule(location, "", [f"NOTE_{step}"], "moved", content, step)

    def retrieve(self, location: str, query_text: str, limit: int = 4) -> List[str]:
        results: List[str] = self.get_transitions(location, limit=min(2, limit))
        remaining = limit - len(results)
        if remaining <= 0:
            return results[:limit]

        tokens: List[str] = []
        seen_toks = set()
        for tok in re.findall(r"\w+", f"{location} {query_text}".lower()):
            if len(tok) >= 2 and tok not in seen_toks:
                seen_toks.add(tok)
                tokens.append(tok)
                if len(tokens) >= 12:
                    break

        picked: List[Tuple[str, str, str]] = []
        seen_keys = set()
        loc_lower = (location or "").strip().lower()

        with self._lock:
            if tokens:
                fts_query = " OR ".join(f'"{tok}"' for tok in tokens)
                try:
                    matched = self._conn.execute(
                        """
                        SELECT r.location, r.outcome, r.content, r.score
                        FROM rules_fts f
                        JOIN rules r ON r.id = f.rowid
                        WHERE rules_fts MATCH ?
                        ORDER BY r.score DESC, bm25(rules_fts)
                        LIMIT ?
                        """,
                        (fts_query, remaining * 3),
                    ).fetchall()
                    matched.sort(
                        key=lambda r: (0 if r[0].strip().lower() == loc_lower else 1, -float(r[3]))
                    )
                    for loc, outcome, content, _ in matched:
                        key = (loc, content)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            picked.append((loc, outcome, content))
                            if len(picked) >= remaining:
                                break
                except sqlite3.OperationalError:
                    pass

            if len(picked) < remaining:
                top_rows = self._conn.execute(
                    "SELECT location, outcome, content FROM rules ORDER BY score DESC, id DESC LIMIT ?",
                    (remaining * 2,),
                ).fetchall()
                for loc, outcome, content in top_rows:
                    key = (loc, content)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        picked.append((loc, outcome, content))
                        if len(picked) >= remaining:
                            break

        for loc, outcome, content in picked:
            tag = _OUTCOME_TAGS.get(outcome, "HỌC")
            results.append(f"[{loc}|{tag}] {content}")
        return results[:limit]

    def count(self) -> int:
        with self._lock:
            r_row = self._conn.execute("SELECT COUNT(*) FROM rules").fetchone()
            t_row = self._conn.execute("SELECT COUNT(*) FROM transitions").fetchone()
            return (int(r_row[0]) if r_row else 0) + (int(t_row[0]) if t_row else 0)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

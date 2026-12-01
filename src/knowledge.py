"""Generic self-learning RAG Knowledge Base backed by SQLite FTS5 with confidence scoring."""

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
    "reflection": "KINH NGHIỆM",
    "lesson": "HỌC",
    "fact": "KIẾN THỨC",
}


class SelfLearningKnowledgeBase:
    """Stores confidence-scored self-learned lessons and static facts with FTS5 retrieval."""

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
                    topic TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'lesson',
                    situation TEXT NOT NULL DEFAULT '',
                    outcome TEXT NOT NULL DEFAULT 'lesson',
                    content TEXT NOT NULL,
                    score REAL NOT NULL DEFAULT 1.0,
                    uses INTEGER NOT NULL DEFAULT 1,
                    step INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    UNIQUE(topic, content)
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS rules_fts USING fts5(
                    topic,
                    situation,
                    content,
                    content='rules',
                    content_rowid='id'
                );

                CREATE TRIGGER IF NOT EXISTS rules_ai AFTER INSERT ON rules BEGIN
                    INSERT INTO rules_fts(rowid, topic, situation, content)
                    VALUES (new.id, new.topic, new.situation, new.content);
                END;

                CREATE TRIGGER IF NOT EXISTS rules_ad AFTER DELETE ON rules BEGIN
                    INSERT INTO rules_fts(rules_fts, rowid, topic, situation, content)
                    VALUES('delete', old.id, old.topic, old.situation, old.content);
                END;

                CREATE TRIGGER IF NOT EXISTS rules_au AFTER UPDATE ON rules BEGIN
                    INSERT INTO rules_fts(rules_fts, rowid, topic, situation, content)
                    VALUES('delete', old.id, old.topic, old.situation, old.content);
                    INSERT INTO rules_fts(rowid, topic, situation, content)
                    VALUES (new.id, new.topic, new.situation, new.content);
                END;
                """
            )
            self._conn.commit()

    def record_lesson(
        self,
        topic: str,
        situation: str,
        content: str,
        outcome: str = "lesson",
        step: int = 0,
        kind: str = "lesson",
    ) -> bool:
        """Store or reinforce a self-learned lesson; deduplicates similar entries in the same topic."""
        clean_topic = (topic or "general").strip()
        clean_sit = (situation or "").strip()
        clean_content = (content or "").strip()
        clean_outcome = (outcome or "lesson").strip()
        clean_kind = "fact" if kind == "fact" else "lesson"
        if len(clean_content) < 5:
            return False

        if clean_kind == "fact":
            init_score = 5.0
        elif clean_outcome == "reflection":
            init_score = 3.0
        else:
            init_score = 1.5
        now = time.time()

        with self._lock:
            exact = self._conn.execute(
                "SELECT id, score, uses FROM rules WHERE topic = ? AND content = ?",
                (clean_topic, clean_content),
            ).fetchone()
            if exact is not None:
                row_id, score, uses = exact
                self._conn.execute(
                    "UPDATE rules SET score = ?, uses = ?, step = ?, updated_at = ? WHERE id = ?",
                    (min(10.0, float(score) + 0.4), int(uses) + 1, int(step), now, row_id),
                )
                self._conn.commit()
                return False

            recent_rows = self._conn.execute(
                "SELECT id, content, score, uses FROM rules WHERE topic = ? AND kind = ? ORDER BY updated_at DESC LIMIT 40",
                (clean_topic, clean_kind),
            ).fetchall()
            for row_id, existing_content, score, uses in recent_rows:
                if _is_similar(clean_content, existing_content, threshold=0.65):
                    self._conn.execute(
                        "UPDATE rules SET score = ?, uses = ?, step = ?, updated_at = ? WHERE id = ?",
                        (min(10.0, float(score) + 0.4), int(uses) + 1, int(step), now, row_id),
                    )
                    self._conn.commit()
                    return False

            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO rules(
                    topic, kind, situation, outcome, content, score, uses, step, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (clean_topic, clean_kind, clean_sit, clean_outcome, clean_content, init_score, int(step), now),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def add_fact(self, topic: str, content: str) -> bool:
        """Store a verified static fact (high base confidence, separate from self-learned lessons)."""
        return self.record_lesson(
            topic=topic,
            situation="Kiến thức cố định",
            content=content,
            outcome="fact",
            step=0,
            kind="fact",
        )

    def _adjust_score_unlocked(self, row_id: int, delta: float) -> None:
        row = self._conn.execute("SELECT score FROM rules WHERE id = ?", (row_id,)).fetchone()
        if row is None:
            return
        new_score = min(10.0, float(row[0]) + float(delta))
        if new_score <= 0.1:
            self._conn.execute("DELETE FROM rules WHERE id = ?", (row_id,))
        else:
            self._conn.execute("UPDATE rules SET score = ? WHERE id = ?", (new_score, row_id))

    def adjust_score(self, rule_id: int, delta: float) -> None:
        """Adjust a rule's confidence score, deleting it if it drops to or below 0.1."""
        with self._lock:
            self._adjust_score_unlocked(rule_id, delta)
            self._conn.commit()

    def reinforce_recent(self, topic: str, delta: float, limit: int = 5) -> None:
        """Reinforce or penalize the most recently updated lessons in a topic after an episode ends."""
        clean_topic = (topic or "general").strip()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id FROM rules
                WHERE LOWER(topic) = LOWER(?) AND kind = 'lesson'
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (clean_topic, limit),
            ).fetchall()
            for (row_id,) in rows:
                self._adjust_score_unlocked(row_id, delta)
            if rows:
                self._conn.commit()

    def retrieve(self, topic: str, query_text: str, limit: int = 4) -> List[str]:
        """Retrieve the most relevant and highest-scoring facts/lessons for a topic & query."""
        if limit <= 0:
            return []

        tokens: List[str] = []
        seen_toks: Set[str] = set()
        for tok in re.findall(r"\w+", f"{topic} {query_text}".lower()):
            if len(tok) >= 2 and tok not in seen_toks:
                seen_toks.add(tok)
                tokens.append(tok)
                if len(tokens) >= 12:
                    break

        picked: List[Tuple[str, str, str]] = []
        seen_keys: Set[Tuple[str, str]] = set()
        topic_lower = (topic or "").strip().lower()

        with self._lock:
            if tokens:
                fts_query = " OR ".join(f'"{tok}"' for tok in tokens)
                try:
                    matched = self._conn.execute(
                        """
                        SELECT r.topic, r.outcome, r.content, r.score
                        FROM rules_fts f
                        JOIN rules r ON r.id = f.rowid
                        WHERE rules_fts MATCH ?
                        ORDER BY r.score DESC, bm25(rules_fts)
                        LIMIT ?
                        """,
                        (fts_query, limit * 3),
                    ).fetchall()
                    matched.sort(
                        key=lambda r: (0 if r[0].strip().lower() == topic_lower else 1, -float(r[3]))
                    )
                    for row_topic, outcome, content, _ in matched:
                        key = (row_topic, content)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            picked.append((row_topic, outcome, content))
                            if len(picked) >= limit:
                                break
                except sqlite3.OperationalError:
                    pass

            if len(picked) < limit:
                top_rows = self._conn.execute(
                    "SELECT topic, outcome, content FROM rules ORDER BY score DESC, id DESC LIMIT ?",
                    (limit * 2,),
                ).fetchall()
                for row_topic, outcome, content in top_rows:
                    key = (row_topic, content)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        picked.append((row_topic, outcome, content))
                        if len(picked) >= limit:
                            break

        results: List[str] = []
        for row_topic, outcome, content in picked[:limit]:
            tag = _OUTCOME_TAGS.get(outcome, "HỌC")
            results.append(f"[{row_topic}|{tag}] {content}")
        return results

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM rules").fetchone()
            return int(row[0]) if row else 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()

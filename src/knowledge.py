"""Lightweight 100% self-learning RAG Knowledge Base using SQLite FTS5 (BM25)."""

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


class SelfLearningKnowledgeBase:
    """Stores AI-discovered game lessons/milestones and retrieves top matches via FTS5 BM25."""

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
                CREATE TABLE IF NOT EXISTS knowledge (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    location TEXT NOT NULL,
                    content TEXT NOT NULL,
                    step INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    UNIQUE(location, content)
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
                    location,
                    content,
                    content='knowledge',
                    content_rowid='id'
                );

                CREATE TRIGGER IF NOT EXISTS knowledge_ai AFTER INSERT ON knowledge BEGIN
                    INSERT INTO knowledge_fts(rowid, location, content)
                    VALUES (new.id, new.location, new.content);
                END;

                CREATE TRIGGER IF NOT EXISTS knowledge_ad AFTER DELETE ON knowledge BEGIN
                    INSERT INTO knowledge_fts(knowledge_fts, rowid, location, content)
                    VALUES('delete', old.id, old.location, old.content);
                END;

                CREATE TRIGGER IF NOT EXISTS knowledge_au AFTER UPDATE ON knowledge BEGIN
                    INSERT INTO knowledge_fts(knowledge_fts, rowid, location, content)
                    VALUES('delete', old.id, old.location, old.content);
                    INSERT INTO knowledge_fts(rowid, location, content)
                    VALUES (new.id, new.location, new.content);
                END;
                """
            )
            self._conn.commit()

    def add(self, location: str, content: str, step: int) -> bool:
        clean_loc = (location or "Không rõ").strip()
        clean_content = (content or "").strip()
        if len(clean_content) < 5:
            return False

        with self._lock:
            recent_rows = self._conn.execute(
                "SELECT content FROM knowledge ORDER BY id DESC LIMIT 30"
            ).fetchall()
            for (existing_content,) in recent_rows:
                if _is_similar(clean_content, existing_content, threshold=0.65):
                    return False

            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO knowledge(location, content, step, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (clean_loc, clean_content, int(step), time.time()),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def retrieve(self, location: str, query_text: str, limit: int = 5) -> List[str]:
        tokens: List[str] = []
        seen_toks = set()
        for tok in re.findall(r"\w+", f"{location} {query_text}".lower()):
            if len(tok) >= 2 and tok not in seen_toks:
                seen_toks.add(tok)
                tokens.append(tok)
                if len(tokens) >= 12:
                    break

        rows: List[Tuple[str, str]] = []
        seen_entries = set()
        loc_lower = (location or "").strip().lower()

        with self._lock:
            if tokens:
                fts_query = " OR ".join(f'"{tok}"' for tok in tokens)
                try:
                    matched = self._conn.execute(
                        """
                        SELECT k.location, k.content
                        FROM knowledge_fts f
                        JOIN knowledge k ON k.id = f.rowid
                        WHERE knowledge_fts MATCH ?
                        ORDER BY bm25(knowledge_fts)
                        LIMIT ?
                        """,
                        (fts_query, limit * 2),
                    ).fetchall()
                    # Prioritize entries from the current location
                    matched.sort(
                        key=lambda r: (0 if r[0].strip().lower() == loc_lower else 1)
                    )
                    for loc, content in matched:
                        key = (loc, content)
                        if key not in seen_entries:
                            seen_entries.add(key)
                            rows.append(key)
                            if len(rows) >= limit:
                                break
                except sqlite3.OperationalError:
                    pass

            if len(rows) < limit:
                recent = self._conn.execute(
                    "SELECT location, content FROM knowledge ORDER BY id DESC LIMIT ?",
                    (limit * 2,),
                ).fetchall()
                for loc, content in recent:
                    key = (loc, content)
                    if key not in seen_entries:
                        seen_entries.add(key)
                        rows.append(key)
                        if len(rows) >= limit:
                            break

        return [f"[{loc}] {content}" for loc, content in rows[:limit]]

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM knowledge").fetchone()
            return int(row[0]) if row else 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()

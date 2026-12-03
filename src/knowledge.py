"""Generic self-learning RAG Knowledge Base backed by SQLite FTS5 with confidence scoring."""

import os
import re
import sqlite3
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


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

VALID_LESSON_TAGS = {"team_plan", "hazard", "setup", "choice", "stall", "endgame", "general"}


def _normalize_tag(tag: Optional[str]) -> str:
    clean = re.sub(r"[^a-z0-9_]", "", str(tag or "").strip().lower())
    return clean if clean in VALID_LESSON_TAGS else "general"


class SelfLearningKnowledgeBase:
    """Stores confidence-scored self-learned lessons and static facts with FTS5 retrieval."""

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

                CREATE TABLE IF NOT EXISTS battles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    won INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    step INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pending_lessons (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL,
                    situation TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    tag TEXT NOT NULL DEFAULT 'general',
                    losses INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(topic, content)
                );

                CREATE TABLE IF NOT EXISTS team_profiles (
                    archetype TEXT PRIMARY KEY,
                    battles INTEGER NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    opp_turns INTEGER NOT NULL DEFAULT 0,
                    opp_switches INTEGER NOT NULL DEFAULT 0,
                    opp_tactical_moves INTEGER NOT NULL DEFAULT 0,
                    tera_uses INTEGER NOT NULL DEFAULT 0,
                    tera_turn_sum INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                );
                """
            )
            for tbl in ("rules", "pending_lessons"):
                cols = {r[1] for r in self._conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if "tag" not in cols:
                    self._conn.execute(
                        f"ALTER TABLE {tbl} ADD COLUMN tag TEXT NOT NULL DEFAULT 'general'"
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
        tag: str = "general",
    ) -> bool:
        """Store or reinforce a self-learned lesson; deduplicates similar entries in the same topic."""
        clean_topic = (topic or "general").strip()
        clean_sit = (situation or "").strip()
        clean_content = (content or "").strip()
        clean_outcome = (outcome or "lesson").strip()
        clean_kind = "fact" if kind == "fact" else "lesson"
        clean_tag = _normalize_tag(tag)
        if len(clean_content) < 5:
            return False

        if clean_kind == "fact":
            init_score = 5.0
        elif clean_outcome == "reflection":
            init_score = 2.0
        else:
            init_score = 1.5
        now = time.time()

        with self._lock:
            exact = self._conn.execute(
                "SELECT id, uses FROM rules WHERE topic = ? AND content = ?",
                (clean_topic, clean_content),
            ).fetchone()
            if exact is not None:
                row_id, uses = exact
                self._conn.execute(
                    "UPDATE rules SET uses = ?, step = ?, updated_at = ? WHERE id = ?",
                    (int(uses) + 1, int(step), now, row_id),
                )
                self._conn.commit()
                return False

            recent_rows = self._conn.execute(
                "SELECT id, content, uses FROM rules WHERE topic = ? AND kind = ? ORDER BY updated_at DESC LIMIT 40",
                (clean_topic, clean_kind),
            ).fetchall()
            for row_id, existing_content, uses in recent_rows:
                if _is_similar(clean_content, existing_content, threshold=0.65):
                    self._conn.execute(
                        "UPDATE rules SET uses = ?, step = ?, updated_at = ? WHERE id = ?",
                        (int(uses) + 1, int(step), now, row_id),
                    )
                    self._conn.commit()
                    return False

            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO rules(
                    topic, kind, situation, outcome, content, tag, score, uses, step, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (clean_topic, clean_kind, clean_sit, clean_outcome, clean_content, clean_tag, init_score, int(step), now),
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

    def reinforce_ids(self, rule_ids: Iterable[int], delta: float) -> None:
        """Reinforce or penalize specific lesson rule IDs retrieved during a match (never touches facts)."""
        unique_ids = []
        seen: Set[int] = set()
        for rid in rule_ids:
            try:
                val = int(rid)
            except (TypeError, ValueError):
                continue
            if val not in seen:
                seen.add(val)
                unique_ids.append(val)
        if not unique_ids:
            return

        with self._lock:
            updated = False
            for rid in unique_ids:
                row = self._conn.execute("SELECT kind FROM rules WHERE id = ?", (rid,)).fetchone()
                if row is not None and row[0] == "lesson":
                    self._adjust_score_unlocked(rid, delta)
                    updated = True
            if updated:
                self._conn.commit()

    def record_battle(self, topic: str, won: bool, summary: str, step: int = 0) -> None:
        """Record match outcome into the separate battles table (never pollutes RAG rules)."""
        clean_topic = (topic or "general").strip()
        clean_summary = (summary or "").strip()
        with self._lock:
            self._conn.execute(
                "INSERT INTO battles(topic, won, summary, step, created_at) VALUES (?, ?, ?, ?, ?)",
                (clean_topic, 1 if won else 0, clean_summary, int(step), time.time()),
            )
            self._conn.commit()

    def get_battle_stats(self, topic: str = "") -> Dict[str, Any]:
        """Return total, wins, losses, and win_rate from the battles table."""
        clean_topic = (topic or "").strip()
        with self._lock:
            if clean_topic:
                row = self._conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(won), 0) FROM battles WHERE LOWER(topic) = LOWER(?)",
                    (clean_topic,),
                ).fetchone()
            else:
                row = self._conn.execute("SELECT COUNT(*), COALESCE(SUM(won), 0) FROM battles").fetchone()
        total = int(row[0]) if row else 0
        wins = int(row[1]) if row else 0
        losses = total - wins
        return {
            "total": total,
            "wins": wins,
            "losses": losses,
            "win_rate": (wins / total) if total > 0 else 0.0,
        }

    def _promote_recurring_pending_unlocked(
        self,
        row_id: int,
        topic: str,
        situation: str,
        content: str,
        tag: str,
        now: float,
    ) -> None:
        self._conn.execute("DELETE FROM pending_lessons WHERE id = ?", (row_id,))
        existing = self._conn.execute(
            "SELECT id, uses FROM rules WHERE topic = ? AND content = ?",
            (topic, content),
        ).fetchone()
        if existing is not None:
            self._conn.execute(
                "UPDATE rules SET uses = ?, updated_at = ? WHERE id = ?",
                (int(existing[1]) + 1, now, int(existing[0])),
            )
            return
        self._conn.execute(
            """
            INSERT OR IGNORE INTO rules(
                topic, kind, situation, outcome, content, tag, score, uses, step, updated_at
            )
            VALUES (?, 'lesson', ?, 'lesson', ?, ?, 1.2, 1, 0, ?)
            """,
            (topic, situation, content, _normalize_tag(tag), now),
        )

    def record_pending_lesson(
        self, topic: str, situation: str, content: str, tag: str = "general"
    ) -> bool:
        """Buffer a tactical lesson from a lost battle in pending_lessons; promote if recurring (>=3)."""
        clean_topic = (topic or "general").strip()
        clean_sit = (situation or "").strip()
        clean_content = (content or "").strip()
        clean_tag = _normalize_tag(tag)
        if len(clean_content) < 5:
            return False

        now = time.time()
        with self._lock:
            exact = self._conn.execute(
                "SELECT id, losses, tag, situation FROM pending_lessons WHERE topic = ? AND content = ?",
                (clean_topic, clean_content),
            ).fetchone()
            if exact is not None:
                row_id, losses, row_tag, row_sit = exact
                new_losses = int(losses) + 1
                if new_losses >= 3:
                    self._promote_recurring_pending_unlocked(
                        int(row_id), clean_topic, row_sit or clean_sit, clean_content, row_tag or clean_tag, now
                    )
                else:
                    self._conn.execute(
                        "UPDATE pending_lessons SET losses = ?, updated_at = ? WHERE id = ?",
                        (new_losses, now, row_id),
                    )
                self._conn.commit()
                return False

            recent_rows = self._conn.execute(
                "SELECT id, content, losses, tag, situation FROM pending_lessons WHERE topic = ? ORDER BY updated_at DESC LIMIT 60",
                (clean_topic,),
            ).fetchall()
            for row_id, existing_content, losses, row_tag, row_sit in recent_rows:
                if _is_similar(clean_content, existing_content, threshold=0.55):
                    new_losses = int(losses) + 1
                    if new_losses >= 3:
                        self._promote_recurring_pending_unlocked(
                            int(row_id), clean_topic, row_sit or clean_sit, existing_content, row_tag or clean_tag, now
                        )
                    else:
                        self._conn.execute(
                            "UPDATE pending_lessons SET losses = ?, updated_at = ? WHERE id = ?",
                            (new_losses, now, row_id),
                        )
                    self._conn.commit()
                    return False

            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO pending_lessons(
                    topic, situation, content, tag, losses, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (clean_topic, clean_sit, clean_content, clean_tag, now, now),
            )
            self._conn.execute(
                """
                DELETE FROM pending_lessons
                WHERE topic = ? AND id NOT IN (
                    SELECT id FROM pending_lessons WHERE topic = ? ORDER BY updated_at DESC LIMIT 200
                )
                """,
                (clean_topic, clean_topic),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def promote_if_pending(self, topic: str, content: str, tag: str = "general") -> bool:
        """Delete matching pending lesson(s) and give +0.5 bonus to the matching rules lesson."""
        clean_topic = (topic or "general").strip()
        clean_content = (content or "").strip()
        clean_tag = _normalize_tag(tag)
        if len(clean_content) < 5:
            return False

        with self._lock:
            rows = self._conn.execute(
                "SELECT id, content, tag FROM pending_lessons WHERE topic = ?",
                (clean_topic,),
            ).fetchall()
            matched_ids: List[int] = []
            for rid, existing, row_tag in rows:
                if existing == clean_content or _is_similar(clean_content, existing, threshold=0.42):
                    matched_ids.append(int(rid))
                elif (
                    clean_tag != "general"
                    and _normalize_tag(row_tag) == clean_tag
                    and _is_similar(clean_content, existing, threshold=0.30)
                ):
                    matched_ids.append(int(rid))
            if not matched_ids:
                return False

            placeholders = ",".join("?" for _ in matched_ids)
            self._conn.execute(f"DELETE FROM pending_lessons WHERE id IN ({placeholders})", matched_ids)

            rule_row = self._conn.execute(
                "SELECT id FROM rules WHERE topic = ? AND kind = 'lesson' AND content = ?",
                (clean_topic, clean_content),
            ).fetchone()
            target_rule_id: Optional[int] = int(rule_row[0]) if rule_row else None
            if target_rule_id is None:
                recent_rules = self._conn.execute(
                    "SELECT id, content FROM rules WHERE topic = ? AND kind = 'lesson' ORDER BY updated_at DESC LIMIT 40",
                    (clean_topic,),
                ).fetchall()
                for rid, rcontent in recent_rules:
                    if _is_similar(clean_content, rcontent, threshold=0.42):
                        target_rule_id = int(rid)
                        break

            if target_rule_id is not None:
                self._adjust_score_unlocked(target_rule_id, 0.5)
            self._conn.commit()
            return True

    def count_pending(self, topic: str = "") -> int:
        """Count lessons currently waiting in pending_lessons."""
        clean_topic = (topic or "").strip()
        with self._lock:
            if clean_topic:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM pending_lessons WHERE LOWER(topic) = LOWER(?)",
                    (clean_topic,),
                ).fetchone()
            else:
                row = self._conn.execute("SELECT COUNT(*) FROM pending_lessons").fetchone()
        return int(row[0]) if row else 0

    def clear_lessons(self, topic: Optional[str] = None) -> int:
        """Delete self-learned lessons (and pending_lessons) while preserving static facts and battle history."""
        with self._lock:
            if topic and topic.strip():
                clean_t = topic.strip()
                cur = self._conn.execute(
                    "DELETE FROM rules WHERE kind = 'lesson' AND LOWER(topic) = LOWER(?)",
                    (clean_t,),
                )
                self._conn.execute(
                    "DELETE FROM pending_lessons WHERE LOWER(topic) = LOWER(?)",
                    (clean_t,),
                )
            else:
                cur = self._conn.execute("DELETE FROM rules WHERE kind = 'lesson'")
                self._conn.execute("DELETE FROM pending_lessons")
            self._conn.commit()
            return int(cur.rowcount)

    def retrieve_with_ids(
        self,
        topic: str,
        query_text: str,
        limit: int = 4,
        tags: Optional[Iterable[str]] = None,
    ) -> List[Tuple[int, str]]:
        """Retrieve (rule_id, formatted_text) pairs, prioritizing matching situation tags first."""
        if limit <= 0:
            return []

        req_tags: List[str] = []
        seen_t: Set[str] = set()
        for t in tags or ():
            nt = _normalize_tag(t)
            if nt != "general" and nt not in seen_t:
                seen_t.add(nt)
                req_tags.append(nt)

        tokens: List[str] = []
        seen_toks: Set[str] = set()
        for tok in re.findall(r"\w+", f"{topic} {query_text}".lower()):
            if len(tok) >= 2 and tok not in seen_toks:
                seen_toks.add(tok)
                tokens.append(tok)
                if len(tokens) >= 12:
                    break

        picked: List[Tuple[int, str, str, str]] = []
        seen_keys: Set[Tuple[str, str]] = set()
        topic_lower = (topic or "").strip().lower()

        with self._lock:
            if req_tags:
                placeholders = ",".join("?" for _ in req_tags)
                tag_rows = self._conn.execute(
                    f"""
                    SELECT id, topic, outcome, content, tag, score, uses, updated_at
                    FROM rules
                    WHERE LOWER(topic) = LOWER(?) AND tag IN ({placeholders})
                    ORDER BY score DESC, uses DESC, updated_at DESC
                    LIMIT ?
                    """,
                    (topic_lower, *req_tags, limit * 3),
                ).fetchall()
                tag_rows.sort(
                    key=lambda r: (
                        0 if ("team_plan" in req_tags and r[4] == "team_plan") else 1,
                        -float(r[5]),
                        -int(r[6]),
                    )
                )
                for row_id, row_topic, outcome, content, _, _, _, _ in tag_rows:
                    key = (row_topic, content)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        picked.append((int(row_id), row_topic, outcome, content))
                        if len(picked) >= limit:
                            break

            if len(picked) < limit and tokens:
                fts_query = " OR ".join(f'"{tok}"' for tok in tokens)
                try:
                    matched = self._conn.execute(
                        """
                        SELECT r.id, r.topic, r.outcome, r.content, r.score
                        FROM rules_fts f
                        JOIN rules r ON r.id = f.rowid
                        WHERE rules_fts MATCH ?
                        ORDER BY r.score DESC, bm25(rules_fts)
                        LIMIT ?
                        """,
                        (fts_query, limit * 3),
                    ).fetchall()
                    matched.sort(
                        key=lambda r: (0 if r[1].strip().lower() == topic_lower else 1, -float(r[4]))
                    )
                    for row_id, row_topic, outcome, content, _ in matched:
                        key = (row_topic, content)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            picked.append((int(row_id), row_topic, outcome, content))
                            if len(picked) >= limit:
                                break
                except sqlite3.OperationalError:
                    pass

            if len(picked) < limit:
                top_rows = self._conn.execute(
                    "SELECT id, topic, outcome, content FROM rules ORDER BY score DESC, id DESC LIMIT ?",
                    (limit * 2,),
                ).fetchall()
                for row_id, row_topic, outcome, content in top_rows:
                    key = (row_topic, content)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        picked.append((int(row_id), row_topic, outcome, content))
                        if len(picked) >= limit:
                            break

        results: List[Tuple[int, str]] = []
        for row_id, row_topic, outcome, content in picked[:limit]:
            tag = _OUTCOME_TAGS.get(outcome, "HỌC")
            results.append((row_id, f"[{row_topic}|{tag}] {content}"))
        return results

    def record_team_profile(
        self,
        archetype: str,
        *,
        won: bool,
        opp_turns: int = 0,
        opp_switches: int = 0,
        opp_tactical_moves: int = 0,
        tera_turn: int = 0,
    ) -> None:
        """Accumulate deterministic opponent behavior statistics per team archetype."""
        arch = re.sub(r"[^a-z0-9_]", "", str(archetype or "").strip().lower()) or "balanced"
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT battles, wins, opp_turns, opp_switches, opp_tactical_moves, tera_uses, tera_turn_sum
                FROM team_profiles WHERE archetype = ?
                """,
                (arch,),
            ).fetchone()
            if row is None:
                battles = 1
                wins = 1 if won else 0
                turns = max(0, int(opp_turns))
                switches = max(0, int(opp_switches))
                tacticals = max(0, int(opp_tactical_moves))
                tera_uses = 1 if tera_turn > 0 else 0
                tera_sum = max(0, int(tera_turn))
                self._conn.execute(
                    """
                    INSERT INTO team_profiles(
                        archetype, battles, wins, opp_turns, opp_switches, opp_tactical_moves,
                        tera_uses, tera_turn_sum, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (arch, battles, wins, turns, switches, tacticals, tera_uses, tera_sum, now),
                )
            else:
                battles = int(row[0]) + 1
                wins = int(row[1]) + (1 if won else 0)
                turns = int(row[2]) + max(0, int(opp_turns))
                switches = int(row[3]) + max(0, int(opp_switches))
                tacticals = int(row[4]) + max(0, int(opp_tactical_moves))
                tera_uses = int(row[5]) + (1 if tera_turn > 0 else 0)
                tera_sum = int(row[6]) + max(0, int(tera_turn))
                self._conn.execute(
                    """
                    UPDATE team_profiles
                    SET battles = ?, wins = ?, opp_turns = ?, opp_switches = ?,
                        opp_tactical_moves = ?, tera_uses = ?, tera_turn_sum = ?, updated_at = ?
                    WHERE archetype = ?
                    """,
                    (battles, wins, turns, switches, tacticals, tera_uses, tera_sum, now, arch),
                )
            self._conn.commit()

    def get_team_profile(self, archetype: str) -> Optional[Dict[str, Any]]:
        """Return aggregated opponent team archetype telemetry, or None if unseen."""
        arch = re.sub(r"[^a-z0-9_]", "", str(archetype or "").strip().lower())
        if not arch:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT battles, wins, opp_turns, opp_switches, opp_tactical_moves, tera_uses, tera_turn_sum
                FROM team_profiles WHERE archetype = ?
                """,
                (arch,),
            ).fetchone()
        if row is None:
            return None
        battles, wins, opp_turns, opp_switches, opp_tactical, tera_uses, tera_sum = (int(x) for x in row)
        return {
            "archetype": arch,
            "battles": battles,
            "wins": wins,
            "win_rate": (wins / battles) if battles > 0 else 0.0,
            "switch_rate": (opp_switches / opp_turns) if opp_turns > 0 else 0.0,
            "tactical_rate": (opp_tactical / opp_turns) if opp_turns > 0 else 0.0,
            "avg_tera_turn": (tera_sum / tera_uses) if tera_uses > 0 else 0.0,
        }

    def format_team_profile(self, archetype: str, min_battles: int = 2) -> str:
        """Format a concise 1-line Vietnamese summary for an opponent team archetype."""
        prof = self.get_team_profile(archetype)
        if not prof or prof["battles"] < min_battles:
            return ""
        sw_pct = int(round(prof["switch_rate"] * 100))
        tac_pct = int(round(prof["tactical_rate"] * 100))
        wr_pct = int(round(prof["win_rate"] * 100))
        sw_note = "hay đổi bài" if sw_pct >= 25 else ("đổi vừa phải" if sw_pct >= 12 else "ít đổi, hay đánh thẳng")
        tera_note = (
            f" | bật Tera TB lượt {prof['avg_tera_turn']:.1f}"
            if prof["avg_tera_turn"] > 0
            else ""
        )
        return (
            f"HỒ SƠ KIỂU TEAM ĐỊCH ({prof['archetype']}, {prof['battles']} trận, WR {wr_pct}%): "
            f"Đổi {sw_pct}% ({sw_note}) | Setup/Status {tac_pct}%{tera_note}"
        )

    def retrieve(self, topic: str, query_text: str, limit: int = 4) -> List[str]:
        """Retrieve the most relevant and highest-scoring facts/lessons for a topic & query."""
        return [text for _, text in self.retrieve_with_ids(topic, query_text, limit=limit)]

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM rules").fetchone()
            return int(row[0]) if row else 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()

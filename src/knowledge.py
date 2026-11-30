"""Structured self-learning RAG Knowledge Base: Rules, Spatial Graph, State-Action Memory & Novelty."""

import os
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from src.vision import hamming_distance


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
    "micro_change": "VI CHỈNH",
    "reflection": "KINH NGHIỆM",
}

_EXPLORE_CANDIDATE_BUTTONS = ["UP", "DOWN", "LEFT", "RIGHT", "A", "B", "START"]


class SelfLearningKnowledgeBase:
    """Stores confidence-scored rules, spatial transitions, per-state action stats, and visit counts."""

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

                CREATE TABLE IF NOT EXISTS state_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    state_hash TEXT NOT NULL,
                    action_seq TEXT NOT NULL,
                    screen_type TEXT NOT NULL DEFAULT '',
                    success_count INTEGER NOT NULL DEFAULT 0,
                    fail_count INTEGER NOT NULL DEFAULT 0,
                    scene_change_count INTEGER NOT NULL DEFAULT 0,
                    last_outcome TEXT NOT NULL DEFAULT '',
                    last_step INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    UNIQUE(state_hash, action_seq)
                );

                CREATE TABLE IF NOT EXISTS state_visits (
                    state_hash TEXT PRIMARY KEY,
                    location TEXT NOT NULL DEFAULT '',
                    visit_count INTEGER NOT NULL DEFAULT 1,
                    first_step INTEGER NOT NULL DEFAULT 0,
                    last_step INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            self._conn.commit()

    def _resolve_state_hash_unlocked(
        self, state_hash: str, table: str, max_dist: int = 3
    ) -> str:
        clean_hash = (state_hash or "").strip().lower()
        if not clean_hash:
            return ""
        if table == "state_visits":
            rows = self._conn.execute(
                "SELECT state_hash FROM state_visits ORDER BY last_step DESC LIMIT 200"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT DISTINCT state_hash FROM state_actions ORDER BY updated_at DESC LIMIT 200"
            ).fetchall()

        best_hash = clean_hash
        best_dist = max_dist + 1
        for (candidate,) in rows:
            if candidate == clean_hash:
                return clean_hash
            dist = hamming_distance(clean_hash, candidate)
            if dist < best_dist:
                best_dist = dist
                best_hash = candidate
        return best_hash if best_dist <= max_dist else clean_hash

    def record_visit(self, state_hash: str, location: str, step: int) -> Tuple[int, bool]:
        """Track visit count for visual state hash (Novelty exploration)."""
        clean_hash = (state_hash or "").strip().lower()
        if not clean_hash:
            return 1, True
        clean_loc = (location or "").strip()

        with self._lock:
            canonical = self._resolve_state_hash_unlocked(clean_hash, "state_visits", max_dist=3)
            row = self._conn.execute(
                "SELECT visit_count FROM state_visits WHERE state_hash = ?",
                (canonical,),
            ).fetchone()
            if row is not None:
                new_count = int(row[0]) + 1
                self._conn.execute(
                    "UPDATE state_visits SET visit_count = ?, location = ?, last_step = ? WHERE state_hash = ?",
                    (new_count, clean_loc, int(step), canonical),
                )
                self._conn.commit()
                return new_count, False

            self._conn.execute(
                "INSERT OR IGNORE INTO state_visits(state_hash, location, visit_count, first_step, last_step) "
                "VALUES (?, ?, 1, ?, ?)",
                (canonical, clean_loc, int(step), int(step)),
            )
            self._conn.commit()
            return 1, True

    def record_state_action(
        self,
        state_hash: str,
        actions: List[str],
        outcome: str,
        screen_type: str,
        step: int,
    ) -> None:
        """Record per-state trial-and-error outcome for Tabu Mask and Policy Cache."""
        clean_hash = (state_hash or "").strip().lower()
        if not clean_hash or not actions:
            return
        action_seq = ",".join(actions)
        clean_outcome = (outcome or "moved").strip()
        clean_screen = (screen_type or "").strip().lower()
        now = time.time()

        inc_fail = 1 if clean_outcome == "blocked" else 0
        inc_succ = 1 if clean_outcome in ("micro_change", "moved", "scene_change") else 0
        inc_scene = 1 if clean_outcome == "scene_change" else 0

        with self._lock:
            canonical = self._resolve_state_hash_unlocked(clean_hash, "state_actions", max_dist=3)
            row = self._conn.execute(
                "SELECT id, success_count, fail_count, scene_change_count FROM state_actions "
                "WHERE state_hash = ? AND action_seq = ?",
                (canonical, action_seq),
            ).fetchone()
            if row is not None:
                row_id, succ, fail, scene_cnt = row
                self._conn.execute(
                    """
                    UPDATE state_actions
                    SET screen_type = COALESCE(NULLIF(?, ''), screen_type),
                        success_count = ?,
                        fail_count = ?,
                        scene_change_count = ?,
                        last_outcome = ?,
                        last_step = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        clean_screen,
                        int(succ) + inc_succ,
                        int(fail) + inc_fail,
                        int(scene_cnt) + inc_scene,
                        clean_outcome,
                        int(step),
                        now,
                        row_id,
                    ),
                )
            else:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO state_actions(
                        state_hash, action_seq, screen_type,
                        success_count, fail_count, scene_change_count,
                        last_outcome, last_step, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        canonical,
                        action_seq,
                        clean_screen,
                        inc_succ,
                        inc_fail,
                        inc_scene,
                        clean_outcome,
                        int(step),
                        now,
                    ),
                )
            self._conn.commit()

    def get_state_action_summary(self, state_hash: str) -> Dict[str, Any]:
        """Return blocked_actions, effective_actions, and untried_buttons for this state."""
        clean_hash = (state_hash or "").strip().lower()
        if not clean_hash:
            return {
                "blocked_actions": [],
                "effective_actions": [],
                "untried_buttons": list(_EXPLORE_CANDIDATE_BUTTONS),
            }

        with self._lock:
            rows = self._conn.execute(
                "SELECT state_hash, action_seq, success_count, fail_count, scene_change_count "
                "FROM state_actions ORDER BY updated_at DESC LIMIT 300"
            ).fetchall()

        matching = [r for r in rows if hamming_distance(clean_hash, r[0]) <= 3]
        aggregated: Dict[str, Tuple[int, int, int]] = {}
        tried_leads: Set[str] = set()

        for _, seq, succ, fail, scene_cnt in matching:
            prev_s, prev_f, prev_sc = aggregated.get(seq, (0, 0, 0))
            aggregated[seq] = (prev_s + int(succ), prev_f + int(fail), prev_sc + int(scene_cnt))
            parts = [p.strip().upper() for p in seq.split(",") if p.strip()]
            if parts:
                tried_leads.add(parts[0])
                if len(parts) == 1:
                    tried_leads.add(parts[0])

        blocked: List[str] = []
        effective_scored: List[Tuple[int, int, str]] = []
        for seq, (succ, fail, scene_cnt) in aggregated.items():
            if fail > 0 and (succ == 0 or fail >= succ + 2):
                blocked.append(seq)
            elif succ > fail:
                effective_scored.append((scene_cnt, succ - fail, seq))

        effective_scored.sort(key=lambda item: (-item[0], -item[1]))
        effective = [seq for _, _, seq in effective_scored[:4]]
        untried = [btn for btn in _EXPLORE_CANDIDATE_BUTTONS if btn not in tried_leads]

        return {
            "blocked_actions": blocked[:8],
            "effective_actions": effective,
            "untried_buttons": untried,
        }

    def get_cached_policy(self, state_hash: str, screen_type: str = "") -> Optional[List[str]]:
        """Return a proven reliable action sequence for System 1 instant reflex."""
        clean_hash = (state_hash or "").strip().lower()
        if not clean_hash:
            return None
        clean_screen = (screen_type or "").strip().lower()

        with self._lock:
            rows = self._conn.execute(
                "SELECT state_hash, action_seq, screen_type, success_count, fail_count, scene_change_count "
                "FROM state_actions WHERE fail_count = 0 ORDER BY scene_change_count DESC, success_count DESC LIMIT 250"
            ).fetchall()

        for row_hash, seq, row_screen, succ, fail, scene_cnt in rows:
            if fail > 0:
                continue
            if hamming_distance(clean_hash, row_hash) > 2:
                continue
            eff_screen = clean_screen or row_screen
            if (scene_cnt >= 1 and succ >= 2) or (eff_screen in ("title", "menu") and succ >= 3):
                actions = [p.strip().upper() for p in seq.split(",") if p.strip()]
                if actions:
                    return actions
        return None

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

        score_map = {
            "reflection": 3.5,
            "scene_change": 2.5,
            "blocked": 1.2,
            "micro_change": 1.2,
            "moved": 1.0,
        }
        init_score = score_map.get(clean_outcome, 1.0)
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

    def record_reflection(self, location: str, content: str, step: int) -> bool:
        """Store a high-priority distilled lesson (e.g. from breaking out of a stuck loop)."""
        return self.record_rule(
            location=location,
            situation="Rút kinh nghiệm thực tế",
            actions=[f"REFLECT_{step}"],
            outcome="reflection",
            content=content,
            step=step,
        )

    def penalize_contradicting_rules(
        self, location: str, actions: List[str], actual_outcome: str
    ) -> None:
        """Decay or delete rules contradicted by new reality."""
        clean_loc = (location or "").strip()
        if not clean_loc or not actions:
            return
        action_seq = ",".join(actions)

        if actual_outcome == "blocked":
            contradicted = ("scene_change", "moved", "micro_change")
        elif actual_outcome in ("moved", "scene_change", "micro_change"):
            contradicted = ("blocked",)
        else:
            return

        placeholders = ",".join("?" for _ in contradicted)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, score FROM rules WHERE LOWER(location) = LOWER(?) AND action_seq = ? AND outcome IN ({placeholders})",
                (clean_loc, action_seq, *contradicted),
            ).fetchall()
            for row_id, score in rows:
                new_score = float(score) - 0.8
                if new_score <= 0.1:
                    self._conn.execute("DELETE FROM rules WHERE id = ?", (row_id,))
                else:
                    self._conn.execute("UPDATE rules SET score = ? WHERE id = ?", (new_score, row_id))
            if rows:
                self._conn.commit()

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
        if from_loc.lower() == to_loc.lower():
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

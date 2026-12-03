"""Unit tests for Spec 011: structured tagged LTM, team profiles, role classifier, and plan-outcome reflection."""

import json
import os
import sqlite3
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from poke_env.battle.move import Move
from poke_env.battle.pokemon import Pokemon
from poke_env.battle.side_condition import SideCondition

from src.agent import GameAgent, _contains_pokemon_species, _is_garbage_lesson
from src.knowledge import SelfLearningKnowledgeBase
from src.llm import BaseLLMClient, LLMResult
from src.tactical_engine import (
    classify_opponent_archetype,
    classify_own_team_roles,
    detect_situation_tags,
)


class _SpyReflectionLLM(BaseLLMClient):
    model_id = "spy-reflection-llm"

    def __init__(self, decision_payloads=None, reflection_payload=None) -> None:
        self.calls = []
        self.decision_payloads = list(decision_payloads or [])
        self.reflection_payload = reflection_payload or {"lessons": []}

    def chat(self, messages, *, json_mode=True, enable_thinking=False, max_tokens=256, tier="fast"):
        self.calls.append({"messages": messages, "tier": tier, "enable_thinking": enable_thinking})
        sys_prompt = messages[0].get("content", "") if messages else ""
        if "lịch sử TEAM PLAN" in sys_prompt:
            return LLMResult(
                text=json.dumps(self.reflection_payload, ensure_ascii=False),
                model=self.model_id,
            )
        if self.decision_payloads:
            payload = self.decision_payloads.pop(0)
        else:
            payload = {
                "thought": "Giữ nhịp tốt thôi.",
                "action": "move:earthquake",
                "team_plan": "Giữ sweeper dọn late game",
            }
        return LLMResult(text=json.dumps(payload, ensure_ascii=False), model=self.model_id)


def _make_mon(species: str, *, hp: str = "100/100", moves=(), item: str = "", ability: str = "") -> Pokemon:
    mon = Pokemon(gen=9, species=species)
    mon.set_hp(hp)
    for mv_id in moves:
        mon._moves[mv_id] = Move(mv_id, gen=9)
    if item:
        mon.item = item
    if ability:
        mon.ability = ability
    return mon


def test_legacy_db_migration_and_tag_prioritized_retrieval() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "legacy_kb.sqlite")
        conn = sqlite3.connect(db_path)
        conn.executescript(
            """
            CREATE TABLE rules (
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
            CREATE TABLE pending_lessons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT NOT NULL,
                situation TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                losses INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                UNIQUE(topic, content)
            );
            """
        )
        conn.commit()
        conn.close()

        kb = SelfLearningKnowledgeBase(db_path=db_path)
        try:
            rule_cols = {r[1] for r in kb._conn.execute("PRAGMA table_info(rules)").fetchall()}
            pending_cols = {r[1] for r in kb._conn.execute("PRAGMA table_info(pending_lessons)").fetchall()}
            assert "tag" in rule_cols, f"Missing tag in rules: {rule_cols}"
            assert "tag" in pending_cols, f"Missing tag in pending_lessons: {pending_cols}"

            assert kb.record_lesson(
                "gen9randombattle",
                "team_plan",
                "Không giữ hazard setter sống khi gặp team nhiều spinner sẽ mất áp lực.",
                tag="hazard",
            )
            assert kb.record_lesson(
                "gen9randombattle",
                "team_plan",
                "Ưu tiên bảo toàn win-con tốc độ cao trước khi phá hết tank đối phương.",
                tag="team_plan",
            )
            assert kb.record_pending_lesson(
                "gen9randombattle",
                "lost late",
                "Đừng ép setup khi tank Unaware của đối phương còn đầy máu.",
                tag="setup",
            )

            rows = kb.retrieve_with_ids(
                "gen9randombattle",
                "kế hoạch win-con endgame hazard",
                limit=2,
                tags=["team_plan"],
            )
            assert len(rows) >= 1
            assert "win-con tốc độ cao" in rows[0][1], f"Expected team_plan lesson first, got {rows}"
        finally:
            kb.close()
    print("[OK] test_legacy_db_migration_and_tag_prioritized_retrieval")


def test_team_profiles_record_and_format() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "profiles.sqlite")
        kb = SelfLearningKnowledgeBase(db_path=db_path)
        try:
            kb.record_team_profile(
                "setup_offense",
                won=True,
                opp_turns=10,
                opp_switches=3,
                opp_tactical_moves=4,
                tera_turn=4,
            )
            # Below min_battles=2 threshold -> empty formatted output
            assert kb.format_team_profile("setup_offense", min_battles=2) == ""

            kb.record_team_profile(
                "setup_offense",
                won=False,
                opp_turns=10,
                opp_switches=3,
                opp_tactical_moves=2,
                tera_turn=6,
            )
            prof = kb.get_team_profile("setup_offense")
            assert prof is not None
            assert prof["battles"] == 2
            assert prof["wins"] == 1
            assert abs(prof["win_rate"] - 0.5) < 1e-6
            assert abs(prof["switch_rate"] - 0.3) < 1e-6
            assert abs(prof["tactical_rate"] - 0.3) < 1e-6
            assert abs(prof["avg_tera_turn"] - 5.0) < 1e-6

            summary = kb.format_team_profile("setup_offense", min_battles=2)
            assert "HỒ SƠ KIỂU TEAM ĐỊCH (setup_offense, 2 trận, WR 50%)" in summary
            assert "Đổi 30% (hay đổi bài)" in summary
            assert "Setup/Status 30%" in summary
            assert "bật Tera TB lượt 5.0" in summary
        finally:
            kb.close()
    print("[OK] test_team_profiles_record_and_format")


def test_role_archetype_and_situation_tag_classifiers() -> None:
    sweeper = _make_mon(
        "garchomp",
        hp="100/100",
        moves=("swordsdance", "earthquake", "outrage"),
        item="lifeorb",
    )
    tank = _make_mon(
        "corviknight",
        hp="90/100",
        moves=("defog", "roost", "uturn"),
        item="leftovers",
    )
    weak = _make_mon("weavile", hp="20/100", moves=("icebeam",))

    opp_setup = _make_mon(
        "volcarona",
        hp="100/100",
        moves=("quiverdance", "flamethrower"),
        item="lifeorb",
    )
    opp_setup.boost("spa", 1)

    battle = SimpleNamespace(
        turn=9,
        active_pokemon=sweeper,
        opponent_active_pokemon=opp_setup,
        team={"p1a: garchomp": sweeper, "p1b: corviknight": tank, "p1c: weavile": weak},
        opponent_team={"p2a: volcarona": opp_setup},
        side_conditions={SideCondition.STEALTH_ROCK: 1},
        opponent_side_conditions={},
    )

    roles_block = classify_own_team_roles(battle)
    assert roles_block.startswith("PHÂN TÍCH VAI TRÒ ĐỘI TA (LẬP PLAN):")
    assert "[Sweeper/Setup" in roles_block
    assert "[Hazard/Phá bẫy + Tank/Pivot" in roles_block
    assert "YẾU - KHÔNG LÀM WIN-CON" in roles_block
    assert "khắc:" in roles_block

    tags = detect_situation_tags(battle, needs_replan=True)
    for expected in ("team_plan", "hazard", "setup", "endgame"):
        assert expected in tags, f"Missing tag {expected} in {tags}"

    assert classify_opponent_archetype({"p2a: volcarona": opp_setup}) == "setup_offense"

    stall_mon = _make_mon(
        "toxapex",
        moves=("recover", "toxicspikes"),
        item="leftovers",
        ability="regenerator",
    )
    assert (
        classify_opponent_archetype(
            {"p2a: toxapex": stall_mon},
            opp_side_conditions={SideCondition.STEALTH_ROCK: 1},
        )
        == "hazard_stall"
    )

    pivot_mon = _make_mon("landorustherian", moves=("uturn", "earthquake"), item="choicescarf")
    assert classify_opponent_archetype({"p2a: landorus": pivot_mon}) == "choice_pivot"

    plain_mon = _make_mon("snorlax", moves=("bodyslam",))
    assert classify_opponent_archetype({"p2a: snorlax": plain_mon}) == "balanced"
    print("[OK] test_role_archetype_and_situation_tag_classifiers")


def test_species_filter_and_plan_outcome_reflection() -> None:
    assert _contains_pokemon_species("Luôn giữ Blissey làm lá bài cuối cùng.")
    assert _contains_pokemon_species("Không nên cho Gholdengo ra sân trước Kingambit.")
    assert not _contains_pokemon_species("Không nên hy sinh wall đặc biệt khi địch còn special sweeper.")
    assert _is_garbage_lesson("Luôn giữ Blissey làm lá bài cuối cùng.")
    assert not _is_garbage_lesson("Khi địch có wall hồi phục, hãy ép hazard và giữ breaker còn khoẻ.")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "reflect.sqlite")
        kb = SelfLearningKnowledgeBase(db_path=db_path)
        try:
            # Pre-seed 2 setup_offense battles so format_team_profile injects into prompt
            for w in (True, False):
                kb.record_team_profile(
                    "setup_offense",
                    won=w,
                    opp_turns=10,
                    opp_switches=2,
                    opp_tactical_moves=4,
                    tera_turn=3,
                )

            llm = _SpyReflectionLLM(
                decision_payloads=[
                    {
                        "thought": "Vào trận ổn áp, giữ sweeper thôi.",
                        "action": "move:earthquake",
                        "team_plan": {
                            "win_con": ["garchomp"],
                            "pivot_support": ["corviknight"],
                            "sack": ["weavile"],
                            "strategy": "Giữ sweeper để dọn bàn cuối trận",
                        },
                    },
                    {
                        "thought": "Sweeper ngã rồi, đổi hướng ngay.",
                        "action": "switch:corviknight",
                        "team_plan": {
                            "win_con": ["corviknight"],
                            "pivot_support": [],
                            "sack": [],
                            "strategy": "Chuyển sang rỉa máu bằng hazard và wall",
                        },
                    },
                ],
                reflection_payload={
                    "lessons": [
                        {
                            "tag": "team_plan",
                            "content": "Luôn giữ Blissey làm tường cuối trận.",  # should be filtered out
                        },
                        {
                            "tag": "team_plan",
                            "content": "Khi win-con chính bị ép ngã sớm, chuyển plan sang ép hazard và bào máu đều.",
                        },
                    ]
                },
            )
            agent = GameAgent(llm=llm, knowledge_base=kb, topic="gen9randombattle")

            agent.decide(
                "Lượt 1",
                ["move:earthquake", "switch:corviknight"],
                needs_replan=True,
                replan_reason="Lượt 1: lập kế hoạch tổng thể đầu trận",
                situation_tags=["team_plan"],
                opp_archetype="setup_offense",
            )
            prompt_t1 = llm.calls[0]["messages"][-1]["content"]
            assert "HỒ SƠ KIỂU TEAM ĐỊCH (setup_offense" in prompt_t1

            agent.decide(
                "Lượt 5",
                ["move:earthquake", "switch:corviknight"],
                needs_replan=True,
                replan_reason="Pokémon chủ lực ngất",
                situation_tags=["team_plan", "hazard"],
                opp_archetype="setup_offense",
            )
            assert len(agent.memory.team_plan_history) == 2
            assert agent.memory.team_plan_history[0]["turn"] == 1
            assert agent.memory.team_plan_history[1]["turn"] == 2

            agent.learn_from_result(
                "Thắng ở lượt 12",
                won=True,
                battle_log="Lượt 1..12",
                telemetry={
                    "archetype": "setup_offense",
                    "opp_turns": 12,
                    "opp_switches": 3,
                    "opp_tactical_moves": 5,
                    "tera_turn": 5,
                },
            )

            # Verify team_profiles updated to 3 battles
            prof = kb.get_team_profile("setup_offense")
            assert prof is not None and prof["battles"] == 3 and prof["wins"] == 2

            # Verify reflection prompt received plan history v1 -> v2
            reflect_call = [
                c for c in llm.calls if "lịch sử TEAM PLAN" in c["messages"][0]["content"]
            ]
            assert len(reflect_call) == 1
            reflect_user = reflect_call[0]["messages"][-1]["content"]
            assert "- v1 (Lượt 1: lập kế hoạch tổng thể đầu trận):" in reflect_user
            assert "- v2 (Pokémon chủ lực ngất):" in reflect_user

            # Verify species-specific lesson was rejected and role-based lesson saved with tag='team_plan'
            saved = kb.retrieve_with_ids(
                "gen9randombattle",
                "win-con ép hazard bào máu",
                limit=5,
                tags=["team_plan"],
            )
            texts = [t for _, t in saved]
            assert any("ép hazard và bào máu đều" in t for t in texts), f"Missing saved lesson: {texts}"
            assert not any("Blissey" in t for t in texts), f"Garbage species lesson leaked: {texts}"
        finally:
            kb.close()
    print("[OK] test_species_filter_and_plan_outcome_reflection")


if __name__ == "__main__":
    test_legacy_db_migration_and_tag_prioritized_retrieval()
    test_team_profiles_record_and_format()
    test_role_archetype_and_situation_tag_classifiers()
    test_species_filter_and_plan_outcome_reflection()
    print("ALL SPEC 011 TESTS PASSED")

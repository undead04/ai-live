# Implementation Plan: Hybrid Tactical Engine (`008-hybrid-tactical-engine`)

## Architecture Alignment (Constitution Check)

- **Principle I (`BaseGame` Decoupling)**: `src/tactical_engine.py` chỉ được import bởi `src/showdown_game.py` (lớp adapter `poke_env`). `src/game.py`, `src/agent.py`, `src/main.py`, `src/trace.py` tuyệt đối không import `poke_env`.
- **Principle II (Deterministic Mechanics & LLM-Directed Decisions)**: Ước lượng sát thương, miễn nhiễm, no-op field, Mega/Z-Move/Tera math nằm trong `src/pokedex_knowledge.py` và `src/tactical_engine.py`, được truyền vào `Observation.text`. LLM quyết định action; tactical rankings không bypass `GameAgent.decide()`. Policy học riêng không còn thuộc kiến trúc hiện hành (see `specs/016-llm-only-brain/`).
- **Principle III (Backend-Agnostic LLM & Safe Action)**: `Observation.legal_actions` chứa danh sách đã soft-mask (chắc chắn không rỗng), đảm bảo fallback `legal_actions[0]` luôn an toàn. `enable_thinking` đi qua `GameAgent.decide()` → `BaseLLMClient.chat()`.
- **Principle IV (Non-Blocking 30fps)**: Tính toán Tầng 1 chạy đồng bộ < 5ms trên CPU khi format observation, không block `get_frame()`/`get_audio()`.

## Module Changes

1. `src/pokedex_knowledge.py`: Mở rộng `ABILITY_NOTES`, `ABILITY_FLAG_IMMUNITIES`, `EXPLOSION_MOVES`, `PARALYSIS_ELECTRIC_MOVES`, và `effective_move_multiplier()` cho chiêu Status + Ability flags (`soundproof`, `bulletproof`, `windrider`, `overcoat`, `damp`, `wonderguard`, `prankster` vs Dark, type/ability status immunities).
2. `src/tactical_engine.py` (NEW): `DamageEstimate`, `ScoredAction`, `TacticalReport`, `resolve_z_move_power`, `resolve_mega_profile`, `estimate_damage_pct`, `estimate_opponent_threat`, `check_field_noop`, `analyze_battle_tactics`.
3. `src/showdown_game.py`: Mở `_build_label_map` cho `+mega`, `+zmove`, `+tera`; theo dõi `_last_chosen_action`; nhúng `TacticalReport` vào `_format_battle()` và `observe()`.
4. `src/config.py`, `src/agent.py`, `src/trace.py`, `src/main.py`, `scripts/eval_battles.py`: Adaptive Thinking flags & wiring, Curated Playbook prompt, `_is_garbage_lesson()`, trace `used_thinking` + `think_reason`.
5. `colab_ai_server.py`, `colab_ai_server.ipynb`: Default `Qwen/Qwen3.5-9B` FP8 trên L4/A100 với T4 auto-fallback về `4B` và `--max-model-len 6144`.
6. `tests/test_tactical_engine.py` (NEW): Unit tests cho toàn bộ Tầng 1, Mega/Z-Move/Tera, Soft Masking, Adaptive Thinking, KB filter và Trace fields.

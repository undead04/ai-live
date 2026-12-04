# Tasks: Deep RL Policy-Value & No-LLM Self-Play / Ranked Mode

- [x] **T001** Create `specs/015-deep-rl-self-play/{spec,plan,tasks}.md` and update `specs/014-self-tuning-tactical-weights/spec.md` with 13-weight + sparse signal + trace sync notes.
- [x] **T002** Add 28-dim `action_features` extraction and duck-typed `nn_policy` residual scoring hook to `src/tactical_engine.py`.
- [x] **T003** Implement lazy-torch PyTorch Actor-Critic, Replay Buffer, PPO-Clip trainer, checkpoint persistence, and automatic rollback in `src/tactical_nn.py`.
- [x] **T004** Wire `no_llm`, `use_neural_policy`, `neural_model_path`, `enable_neural_training` into `src/config.py`, `src/showdown_game.py` (`rl_trajectory`), and `src/main.py` (`--no-llm`, `--use-nn`, `--rl-train`, `--rl-only`).
- [x] **T005** Implement headless Self-Play & mixed-bot trainer `scripts/train_rl.py`.
- [x] **T006** Add unit tests in `tests/test_tactical_nn.py`, update `.env.example` and `README.md`, and run all verification gates + live smoke training on localhost:8000.

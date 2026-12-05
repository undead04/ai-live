# Data Model: LLM-Only Battle Brain

This change adds no persistent data entities. It removes the RL trajectory and standalone policy checkpoint data.

## Existing Runtime Contracts

### Battle Observation

- **text**: Deterministic battle mechanics, scouting, and tactical summary supplied to the agent.
- **legal_actions**: Actions currently accepted by the game adapter.
- **info**: Turn and battle metadata, including optional thinking/replanning signals.

### Agent Decision

- **action**: Must match one of the observation's legal actions.
- **used_fallback**: Indicates that the LLM response could not be used.
- **thought/model/latency metadata**: Existing trace and presentation fields remain unchanged.
- **guided output**: `threat_analysis`, `candidate_comparison`, and a legal `action_id`; `updated_plan` is required only during a Python-triggered replan.
- **replan state**: Pending trigger/reason and the last accepted plan turn are persisted with `AgentMemory`; an invalid plan does not replace the current plan or clear the trigger.
- **debug trace**: Includes the dynamic JSON Schema and switch-loop warning alongside the rendered prompt and source observation.

### Battle Telemetry

- **hp_margin**: Existing deterministic end-of-battle summary remains.
- **rl_trajectory**: Removed; no consumer remains after the policy-training lifecycle is deleted.
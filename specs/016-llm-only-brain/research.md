# Research: LLM-Only Battle Brain

## Decision 1: Keep deterministic tactical analysis as LLM context

- **Decision**: Retain game-mechanics calculations, action masking, tactical rankings, and battle scouting. Remove policy-specific feature vectors and direct fast-path action selection.
- **Rationale**: These calculations provide reliable facts and summaries, but direct action routing would bypass the requested LLM decision-maker.
- **Alternatives considered**: Remove all tactical analysis. Rejected because it would discard tested game-rule knowledge and force the LLM to infer mechanics from raw state.

## Decision 2: Retain the LLM inference backends and their dependencies

- **Decision**: Keep remote Colab, vLLM, mock, and local Transformers clients. Keep PyTorch/Transformers optional dependencies only where required by local LLM inference.
- **Rationale**: The request keeps the LLM as the brain; removing its local inference runtime would disable an existing LLM backend rather than remove a separate policy.
- **Alternatives considered**: Remove every tensor-related dependency. Rejected because local Transformers inference depends on them and is still an LLM backend.

## Decision 3: Preserve legal action safety and forced-action optimization

- **Decision**: For multiple choices, ask the LLM and validate its response. For exactly one legal action, execute the forced action without inference. On invalid output or inference failure, use a legal deterministic fallback.
- **Rationale**: This preserves the existing agent safety guarantee without creating a second strategic decision path.
- **Alternatives considered**: Require LLM inference for forced actions. Rejected because it adds latency without a decision to make.

## Decision 4: Remove training artifacts instead of archiving executable code

- **Decision**: Remove the separate policy implementation, trainer, dedicated tests, and policy checkpoints; replace outdated current docs/spec claims with the new architecture.
- **Rationale**: Leaving the dormant trainer, checkpoint, and command options would keep the unwanted capability discoverable and maintainable.
- **Alternatives considered**: Leave the subsystem behind a disabled flag. Rejected because the request is to remove it.

## Unknowns

None remain that block implementation.
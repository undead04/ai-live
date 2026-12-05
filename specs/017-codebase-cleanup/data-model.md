# Data Model: Dead-Code Cleanup and Source Modularization

This refactor adds no persistent data or runtime entities. The planning model is an inventory of code contracts and their migration state.

## Code Contract Inventory

| Contract kind | Examples | Required disposition |
|---|---|---|
| Runtime symbol | Function, class, module, constant | Retain, move, or remove after caller and behavior review |
| Callable parameter | Function/method parameter and default | Retain if passed/read or externally relied upon; otherwise remove with all callers updated |
| Configuration surface | CLI flag, environment key, config field | Preserve if supported; remove only when all active uses and docs are retired |
| Import path | `src.*` module path or exported symbol | Keep compatible or migrate all repository and documented callers together |
| Test contract | Assertion, fixture, helper, test module | Retain supported behavior coverage; delete only tests for retired behavior/dead-only contracts |

## Migration States

- **Unreviewed candidate**: Suspected dead code or oversized responsibility; no changes yet.
- **Verified retained**: Used by active callers or required to test supported behavior.
- **Moved**: Implementation extracted into a responsibility-oriented package; old path may re-export during migration.
- **Removed**: Confirmed retired/unused contract and any tests that exclusively cover it are removed.
- **Validated**: Focused tests/import checks pass for the changed boundary.

## Invariants

- Removing a contract requires checking runtime, dynamic, CLI/configuration, documentation, script, notebook, and test use.
- A moved symbol has one implementation; any compatibility facade only re-exports/delegates.
- Migration must not change battle semantics, legal-action guarantees, optional dependency behavior, or streaming concurrency boundaries.

# Rules for agents in OpenTomo

Read `RULES.md` first, then the part of `tools/CONTRACT.md` that you need.

- **Literature & theory only.** OpenTomo is 100% isolated and paper-based. Never contact external quantum hardware, live QPU services, or external live-LLM APIs. Never read or copy keys, tokens, `.env` files, or private files from outside this repository.
- **Question numbering (`9xxxxx`).** All questions in OpenTomo use the `OT-900001+` sequence (`OT-900001`, `OT-900002`, ...).
- **Immutability.** Write only inside your assigned paths. Never edit a frozen card, a frozen checker, a sealed attempt, a review of another agent, or `ledger/events.jsonl` by hand.
- **Rule 7 (User gate).** Only the user opens questions, confirms Grade A / L3–L4 decisions, rules on disputes/challenges, and changes repository visibility. Never run `oq open` or `oq confirm` without the user's own words.
- **Privacy gate.** This repository and its GitHub Issue mirror (`hmyuuu/OpenTomo`) are strictly **PRIVATE**. Never publish or mirror secrets, hidden keys (`bench/keys/`), private fixtures (`cases_private/`), or absolute home paths.
- **Resource limits.** Set `RAYON_NUM_THREADS=1 QISKIT_PARALLEL=FALSE OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`. Stay under 4 GiB RAM. Scratch goes to `.tmp/` in this repo.
- **Do not commit or push** unless explicitly instructed as the orchestrator.

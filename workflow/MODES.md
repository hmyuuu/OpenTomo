# OpenTomo Multi-Agent Orchestration Modes (Rolling Pool + Private `ghfs`)

OpenTomo adapts the rolling-pool architecture (thin-prompt worker, thick-wrapper orchestrator, refill-first pool, strict privacy gates) to **literature-based open research** backed by the cryptographic `tools/oq` verification kernel and a private `hmyuuu/OpenTomo` GitHub Issue mirror via `@ghfs/cli`.

## Hard Invariants

1. **Private-Only Boundary:** Every `oq-pipe ghfs` / `oq-pipe issue` command runs `assert_repo_private("hmyuuu/OpenTomo")` and `audit_private_payload()`. Never push or mirror OpenTomo research to any public repository.
2. **Keep Hidden Fixtures Local:** `bench/keys/`, `cases_private/`, `.ghfs/`, `.local/`, `.tmp/`, and credentials stay strictly local and gitignored.
3. **Numbering Convention:** All open questions start at **`OT-900001`** (`9xxxxx`).
4. **Dual-Tier Review Gate:**
   - **L1–L2 attempts:** Fast acceptance via `oq decide` once the frozen sandboxed `oq check` passes (no duplicate, no open `blocker`/`high` finding, no disagreeing review).
   - **L3–L4 and Grade A attempts:** Require an independent opposite-family review plus Rule-7 human confirmation (`oq confirm`).
5. **Literature / Theory Only:** `hardware: "none"` for all questions; zero quantum hardware contact.

## 4-Slot Rolling Pool (`tools/bin/oq-pipe pool`)

| Track | Quota | Primary Agent | Prompt Style | Gate |
|---|---:|---|---|---|
| **`poser`** | 1 | `Opus` or `Astra` (cross-audited by opposite family before `oq open`) | Clean literature spec + verified baselines | `oq validate`, `oq checker-test`, cross-model audit, human `oq open` |
| **`solve`** | 2 | `Astra` (`gpt-6.3-astra`) / `Opus` (`opus`) | **Ultra-thin 4–5 line prompt** over `oq prepare` workspace | `oq submit` + sandboxed `oq check` + `oq decide` (L1–L2 auto-accept; L3–L4 -> `review`) |
| **`review` / `audit`** | 1 | Strictly **opposite model family** from author | Strict verification & recomputation checklist | `oq review` + `oq decide` + human `oq confirm` for L3–L4 / Grade A |

## `ghfs` Offline Issue Mirror

- `tools/bin/oq-pipe ghfs init-labels` — create standard labels on private `hmyuuu/OpenTomo`.
- `tools/bin/oq-pipe issue post-question OT-900001 --sync` — post sanitized card to private `hmyuuu/OpenTomo` and mirror into `.ghfs/issues/`.
- `tools/bin/oq-pipe ghfs sync` — refresh `.ghfs/` local markdown mirror (`bunx @ghfs/cli@0.2.9`).
- `tools/bin/oq-pipe ghfs execute` (dry-run) / `tools/bin/oq-pipe ghfs execute --run` — apply queued label/comment/state changes after privacy scan.

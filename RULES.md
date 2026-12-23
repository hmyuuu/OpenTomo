# OpenTomo rules

Version 1. Dual-tier review gate (fast checker-only acceptance for L1–L2; strict opposite-family review + human confirmation for L3–L4 / Grade A), private `hmyuuu/OpenTomo` GitHub Issues + `ghfs` mirror, and 4-slot rolling-pool orchestration. Strictly literature/theory/simulation-based (no quantum hardware).

## Loop

open question -> attempt -> machine check -> review by another model family -> decision and rank -> benchmark task and new questions

## Seven rules

1. **Question first.** No attempt without a card that says how an answer is checked.
2. **The poser is not the solver.** `oq open` freezes the card and the checker and logs their hash.
3. **An attempt is a sealed package.** A "no", a null and a partial result are valid answers.
4. **Machine check first; dual-tier review.** L1–L2 attempts may be accepted on a passing sandboxed machine check (no duplicate, no open `blocker`/`high` finding, no disagreeing review). L3–L4 and Grade A attempts require an independent review by another model family (`confirm` or `confirm-with-qualifier`) plus human confirmation. Claude and Fable are one family.
5. **Accepted is provisional.** Any non-author can challenge.
6. **An accepted result becomes a benchmark task and names its open ends.**
7. **The user steers.** Only the user opens questions, rules on disputes, and confirms Grade A / L3–L4 results.

## States

| Thing | States |
|---|---|
| Question | `proposed` `open` `partly-answered` `answered` `hold-hardware` `retired` |
| Attempt | `submitted` `check-failed` `checked` `needs-changes` `not-accepted` `waiting-user` `accepted` `revoked` |
| Check | `pass` `fail` `error` (an `error` is a tool or checker fault; run it again) |
| Verification status | `self-reported` < `replayed` < `reviewed` < `machine-verified` < `human-confirmed` |
| Review verdict | `confirm` `confirm-with-qualifier` `narrow-claim` `needs-changes` `reject` |
| Finding severity | `blocker` `high` `medium` `low` `info` |

## Decision rule (`oq decide`)

An attempt is accepted when all applicable conditions hold:
1. The latest check of this exact sealed hash passed (and the sealed attempt files still match `SHA256SUMS`).
2. It is not a duplicate of an earlier attempt.
3. For L3–L4 or Grade A (or whenever any review exists): a review of this exact hash, by another model family, says `confirm` or `confirm-with-qualifier`, and every other review of it agrees. For L1–L2 with zero reviews, the passing frozen checker suffices (`replayed` status) unless a later review disagrees or opens a `blocker`/`high` finding.
4. No `blocker` or `high` finding on it is open.

What happens otherwise. The order of the reviews never matters.

| Situation | Next state |
|---|---|
| All reviews say `reject` | `not-accepted`; the attempt is kept |
| Worst verdict is `needs-changes` or `narrow-claim`, no confirm, first round | `needs-changes`; one new attempt with `revises` set |
| The same, second round | `waiting-user` (dispute) |
| A confirm next to a `needs-changes`, `narrow-claim` or `reject` | `waiting-user` (dispute) |
| The four conditions hold and the level is L3 or L4, or the grade is A | `waiting-user` (grade A) |
| The user confirms this exact decision hash and the four conditions still hold | `accepted`, `human-confirmed` |
| The user declines | `needs-changes` or `not-accepted`, as the user says |
| Accepted, then a new open `blocker` or `high` finding, or a failed latest check | `revoked` until it is resolved and decided again |
| Accepted, then a challenge is upheld | `revoked` for good; a repair is a new attempt |
| A challenge is dismissed | No change |

A finding is closed by its reviewer, by another non-author reviewer, or by the user, with evidence. Never by the author. The user rules on challenges.

A question is `open` until an attempt is accepted, `partly-answered` after L0 to L2, `answered` after L3 or L4. It falls back when that attempt is revoked.

## Grade and level

| Grade | Meaning |
|---|---|
| A | The question as posed is settled. A clean "no" counts. |
| B | A stated sub-case, or a new record. |
| C | A reproduction, an independent confirmation, or a small improvement. |

| Level | Points | Meaning |
|---|---|---|
| L0 | 0 | Valid package, no progress past the known record. |
| L1 | 10 | A checked partial or negative result on a stated sub-case. |
| L2 | 20 | Moves the record by more than the threshold. |
| L3 | 50 | Answers the question as posed; status at least `reviewed`. |
| L4 | 100 | L3, `machine-verified`, and the next instance is solved. |

The level is the lower of the checker's level and the reviewer's level. Results on one question are ordered by level, status, metric, cost.
Credit is the gain in points over the question's reference answer at the time of the decision. Decisions are made one at a time, so two attempts never earn the same step.
Splitting a claim earns nothing: ten L1 results on one question are worth 10 points together. A reproduction is welcome, gets grade C and 0 points.
Every answer to a question that the literature already solved counts as a reproduction, whatever the author calls it.
A benchmark score is the mean over all planned runs. A missing or failed run counts as 0.

## Evidence

- Report exact values, certified bounds, or `before -> after (delta; 95% CI)` for stochastic simulations.
- Tag every claim: `[EXACT-WITNESS]` `[SDP-CERTIFIED]` `[DERIVATION]` `[LEAN-PROVEN]` `[SIM-MODEL]` `[LITERATURE-REPRO]` `[HYPOTHESIS]`.
- Keep negative results and every evaluated configuration in `attempts_log.jsonl`.
- Cite real published papers / arXiv identifiers for every baseline and known bound.
- Question IDs follow `OT-900001+` (`9xxxxx` convention).

## Limits

- Strictly offline theory, mathematics, and classical simulation only. No quantum hardware calls and no live external LLM API calls.
- Never copy private keys, credentials, or external private data into this repository.
- Peak memory under 4 GiB per session. Single-thread math env vars (`OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=1 QISKIT_PARALLEL=FALSE`).

## What the tool can and cannot prove

All agents run as one OS user on one machine, and an agent states its own name, family and session. So these are records, not proofs:
who solved, who reviewed, that a hidden value stayed unread, and that `--by user` was really the user. The orchestrator fills in the session ids it started,
`oq doctor` lists every user action for the user to check, and the git history anchors the event log. A hash proves that a file did not change. It does not prove who wrote it.

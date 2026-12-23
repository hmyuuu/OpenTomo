# File and command contract (v0)

Python 3.10+ standard library only for `oq`. JSON is UTF-8, 2-space indent. Times are UTC `YYYY-MM-DDTHH:MM:SSZ`.
Model families: `anthropic` (Claude, Fable), `openai` (Codex, GPT), `google` (Gemini), `moonshot` (Kimi), `xai` (Grok), `human`.

## Module split

| File | Owner | Holds |
|---|---|---|
| `tools/oq` | builder A | Thin launcher. Imports every `oqlib` module that has `register(sub)` and dispatches. Works from any folder; `--root DIR` or `OQ_ROOT` picks another repo (tests use temp repos). |
| `tools/oqlib/core.py` | builder A | Paths, JSON, hashing, families, event log, card validation, derived state. The API below. |
| `tools/oqlib/life.py` | builder A | `new validate checker-test open prepare submit check review decide confirm decline challenge resolve resolve-finding doctor` |
| `tools/oqlib/views.py` | builder B | `rank spawn board ledger` |
| `tools/oqlib/bench.py` | builder B | `bench freeze`, `bench plan`, `bench run-record`, `bench leaderboard` |
| `tools/oqlib/site.py`, `site_src/` | builder B | `site build` -> `site/` |

`core.py` API that other modules may use (builder A writes this first):

```python
class OqError(Exception)                      # message for the user; the launcher prints it and exits 1
root() -> Path
questions() -> list[dict]                     # all cards, sorted by id; card["_dir"] is the Path
question(qid) -> dict
attempts(qid) -> list[dict]                   # attempt.json + "_dir", "seal" (sha256 of SHA256SUMS), "state", "level", "verification", "grade", "check", "reviews", "decision"
events() -> list[dict]                        # verified hash chain
append_event(kind, ref, actor, data) -> dict
tree_sha256(path, exclude=()) -> str          # hash over sorted relative path + file sha256
family_of(name_or_family) -> str
POINTS = {0: 0, 1: 10, 2: 20, 3: 50, 4: 100}
STATUS_ORDER = ["self-reported", "replayed", "reviewed", "machine-verified", "human-confirmed"]
```

State is **derived** from files and events. No command edits a state by hand, except that `question.json` holds `status: proposed | hold-hardware` before `open`.

**Implemented in v1:** `new` (9xxxxx IDs), `decline`, `challenge`, `resolve`, `resolve-finding`, `python: "quantum"` / `"lean"` checker runtimes, dual-tier review gate (L1–L2 fast checker acceptance; L3–L4 / Grade A opposite-family review + human confirmation), and `tools/bin/oq-pipe` (4-slot rolling pool + private `ghfs` issue mirror).

## Question folder `questions/OT-900001-<slug>/`

`question.json` fields (see any imported card): `id slug title domain profile status priority origin poser statement next_step open_part known answer_type acceptance falsifier metric milestones budget hardware vacuity_check notes_for_solver related legacy_results refs`.
Before `open`, all of these must be filled: `poser {agent, family, session}`, `statement`, `answer_type`, `falsifier`, `vacuity_check`,
`acceptance {checker: "checker/check.py", rule, improvement_threshold, python: "system" | "quantum" | "lean", check_minutes, verifier: "required" | "optional", inputs: [{path, sha256}]}`
(`verifier: "optional"` when the checker alone decides the whole claim, as for a proof or an exact witness; `inputs` are read-only source files outside the repo),
`metric {text, name, direction: "min" | "max", unit}`, `milestones {L1, L2, L3, L4}`, `budget {class: "S" | "M" | "L", ram_gib, wall_minutes, colab}`.
`python: "quantum"` uses `$OQ_QUANTUM_PYTHON` or `./.venv/bin/python` when configured; literature cards default to `python: "system"`.

`checker/`
- `check.py <attempt_dir>` accepts **any** candidate. It prints progress if it wants, and one JSON object as its **last** stdout line:
  `{"valid": true, "level": 2, "score": 0.73, "improves_record": true, "message": "..."}`. `level` is 0 to 4, `score` is a number or null.
  Optional keys: `machine_verified` (true only when a kernel or an exact certificate settles the claim at this level), `detail` (object).
  Exit 0 when it reached a verdict (also for `valid: false`). Any other exit is a checker error. It never writes into the attempt.
- `ANSWER_FORMAT.md` defines `answer.json`.
- `cases/<name>/` are small attempt folders (at least `answer.json`) with `expect.json` `{"valid": ..., "level": ...}`.
  Needed: at least 1 known-good case; at least 4 refusals, including an empty answer, a trivial answer (`vacuity_check`), an overclaim and a malformed answer. A trivial but well-formed answer may be `valid: true, level: 0`.
- `cases_private/` has the same form, for every case that would show a solver a good answer or a hidden value. `prepare`, the site and benchmark tasks never copy it.
  Hidden values live in `bench/keys/OT-900001/` (gitignored); the card holds only their sha256.
  The needed known-good case may be private. `checker-test` runs both folders.

`FROZEN.json` is written by `oq open`: hashes of `question.json` and `checker/`, approver, approval text, time.

## Attempt `attempts/A01/`

| File | Content |
|---|---|
| `attempt.json` | `question`, `agent {name, model, family, session}`, `claim_type: full \| partial \| negative \| null \| reproduction`, `addresses`, `builds_on: [ids]`, `revises: "A01" \| null`, `exit: COMPLETE \| PARTIAL \| DO_NOT_SUBMIT`, `claimed_level`, `cost {tokens, wall_minutes}` (null when unknown), `created` |
| `answer.json` | Machine-readable answer for the checker. |
| `ANSWER.md` | Sections `## Result`, `## Analysis`, `## What is not claimed`, `## Open ends` (a bullet list). |
| `verify.py` | Required unless the card says `verifier: "optional"`. Deterministic. Last stdout line is a JSON verdict like the checker's. Includes negative controls. |
| `verification_output.txt` | Output of `verify.py`. |
| `attempts_log.jsonl` | Every configuration that was evaluated. |
| `SHA256SUMS` | Seal over all other files. |
| `data/ trace/ lean/ proof.md sources.md log.md` | Optional. |

`oq submit OT-900001 <workdir>` copies only these names (no symlinks, no hidden files, file and total size limits), seals, and gives the next `Ann`.
`oq prepare OT-900001 <dir>` makes the solver's work folder: card, `ANSWER_FORMAT.md`, `check.py`, public `cases/`, rules. No private cases, attempts, reviews or keys.
The question must be `open`, `partly-answered` or `answered`. The solver session must differ from the poser session. `DO_NOT_SUBMIT` is refused.
If this solver session or family has an attempt here in `needs-changes`, the new one must set `revises`, or give `new_approach` with a reason, which the user sees on the board.

`oq check OT-900001 A01` writes `checks/A01-K01.json` with one line per item: seal, required files and sections, schemas, verifier replay, frozen checker hash, checker verdict, negative controls, duplicate, leak scan. Result `pass`, `fail` or `error`.

- **Isolation (`sandbox-exec` on macOS).** The solver's code runs in a clean temp copy with a time limit. It gets no network, writes only in that copy, and no reads under the home folder except that copy, the interpreter and `acceptance.inputs`.
  So `bench/keys/`, other attempts and reviews are unreadable to it. If the sandbox does not work on this machine, the result is `error`, never `pass`.
  The frozen checker runs apart, on a second pristine copy: no network, writes only in temp, reads allowed.
- **Pass** needs all of: seal, files and schemas good; the checker exits 0 with `valid: true`; the verifier (when required) exits 0, says `valid: true`, and equals its stored verdict.
  The **checker is the authority** on level and score. The verifier only shows that the solver's own computation reproduces.
- **Negative controls** run the checker on (1) an empty answer, (2) the answer with its largest field removed, (3) the answer with one value changed. (1) must be `valid: false`. For an attempt at L1 or higher, (2) must be `valid: false` or a lower level. (3) is only recorded, because a changed answer can still be right.
- **Duplicate** means the same canonical `answer.json` as an earlier attempt on this question. It fails, unless `claim_type` is `reproduction`.
- **`error`** is a crash or timeout of the checker, or a missing sandbox. The attempt stays `submitted` and can be checked again.

## Review `reviews/A01-R01/`

`review.json`: `attempt`, `attempt_seal`, `reviewer {name, model, family, session}`, `verdict`, `level_confirmed`, `grade_proposed`, `machine_verified` (bool, with `machine_verified_by` text),
`recomputed: [{claim, decisive, author_value, reviewer_value, agrees, method}]` (at least 1 with `decisive: true`: the number or statement that the level rests on), `findings: [{id, severity, status: open | closed, text, repair, survives}]`, `doubts` (text), `created`.
Plus `REVIEW.md`, optional `recompute.py`, `recompute_output.txt`, and `SHA256SUMS`. `oq review OT-900001 A01 <reviewdir>` assigns the id and full finding ids `OT-900001/A01/R01/F01`.
It refuses the author's family, the author's session, a wrong seal, an attempt whose latest check did not pass, and a confirming verdict when no decisive recomputation agrees or any recomputation disagrees.
`machine-verified` needs the checker's flag and the reviewer's flag. A reviewer who adds a qualifier that removes part of the claim must lower `level_confirmed`.

## Decision `decisions/A01-D01.json`

`outcome`, `reason`, `rule_items` (each of the 4 conditions with true/false and the evidence), `grade`, `level`, `verification`, `qualifiers`, `seal`, `check_used`, `reviews_used`, `round`,
`reference {attempt, seal, level, score} | null` (the reference answer just before this decision), `score`, `points_gained`, `rules_sha256`, `created`. Decisions take the ledger lock, one at a time.
`oq confirm OT-900001 A01 --by user --approval "<the user's words>"` ends `waiting-user`. It records the sha256 of the decision file and reruns the 4 conditions first.
`oq decline OT-900001 A01 --by user --to needs-changes | not-accepted --reason "..."` is the other way out.

## Challenge `challenges/C01.json`

`target`, `target_seal`, `challenger`, `text`, `evidence`, `created`. `oq resolve ... --as upheld | dismissed --by user --reason "..."` writes the ruling as an event.
`oq resolve-finding <finding-id> --by <agent or user> --evidence "..."` closes a finding by an event; the sealed review does not change. The attempt's author is refused.

## Event log `ledger/events.jsonl`

One JSON object per line: `seq utc kind ref actor data prev hash`. `hash` = sha256 of the canonical JSON (sorted keys, no spaces, UTF-8) of the other fields; `prev` = hash of the line before (64 zeros for the first).
An event about a file carries `data.artifact` and `data.sha256`. Ids and `seq` are given out under the lock.
Kinds: `question.imported question.proposed question.opened attempt.submitted attempt.checked review.added decision.made user.confirmed challenge.opened challenge.resolved finding.resolved user.declined bench.frozen bench.planned bench.run`.
`oq doctor` fails on: a broken chain, a frozen file that changed, a broken seal, a review of the same family, an accepted attempt without the 4 conditions, an unknown state, a private key or token pattern,
an artifact whose hash differs from its event, and a committed ledger (`git show HEAD:ledger/events.jsonl`) that is not a prefix of the current one.

## Benchmark

`bench/tasks/BT-OT-900001-<solve|review|extend>/`: `TASK.md`, `task.json {id, kind, question, frozen, canary, budget, milestones, baseline, source_decision_sha256, open_book, withdrawn}`, `checker/` (solve, extend). Answers go to `bench/keys/` (gitignored).
`open_book: true` marks a task whose answer is already in the repo history or in public sources. A task is `withdrawn` when its source result is revoked.
`bench plan` writes `bench/plans/<plan-id>.json` {tasks with their sha256, configuration {model, family, effort, harness}, trials} before any run.
`bench/runs/<run-id>.json`: `plan`, `task`, `trial`, `checker_output`, `exit`, `cost`, `created`. Level and points are derived from the checker output, never typed in.
The leaderboard divides by the planned trials (a missing or failed run is 0) and marks an unfinished plan as incomplete. `bench/LEADERBOARD.md` is generated.

## Tests

`python3 -m unittest discover -s tests` runs offline in under 60 s and never touches the real `questions/` or `ledger/`. Each guard has a test that fails when the guard is removed.

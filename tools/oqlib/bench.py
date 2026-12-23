"""Benchmark: freeze tasks from an accepted answer, plan runs, record runs, leaderboard.

Rules that this file keeps:
- A task folder never holds the accepted answer, a private case or anything from bench/keys/. A copy filter keeps
  them out, and leak_scan() refuses the folder when one gets in.
- A run needs a plan. Level and points come from the frozen checker's output.
- The score divides by the planned trials. A missing or failed run is 0.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import core, life, views

KINDS = ("solve", "review", "extend")
PRIVATE = {"cases_private", "keys"}
EXITS = ("COMPLETE", "PARTIAL", "DO_NOT_SUBMIT", "timeout", "crash", "no-answer")


def base():
    return core.root() / "bench"


def read_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def sha_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def scratch(prefix):
    d = core.root() / ".tmp"
    d.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=d))


# ---------- leak scan ----------

def squeeze(s):
    return re.sub(r"\s+", "", s)


def canon(x):
    return squeeze(json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def answer_parts(answer, short=12, long=16):
    """Distinctive pieces of an answer: [(piece, core)]. The whole answer and its largest field are core."""
    parts = []
    whole = canon(answer)
    if len(whole) >= 8:
        parts.append((whole, True))
    if isinstance(answer, dict) and answer:
        fields = {k: canon(v) for k, v in answer.items()}
        big = max(fields, key=lambda k: len(fields[k]))
        parts += [(v, k == big) for k, v in fields.items() if len(v) >= short]

    def leaves(x):
        if isinstance(x, str):
            yield x
        elif isinstance(x, (dict, list)):
            for v in x.values() if isinstance(x, dict) else x:
                yield from leaves(v)
    return parts + [(squeeze(s), False) for s in leaves(answer) if len(squeeze(s)) >= long]


def result_lines(folder):
    p = Path(folder) / "ANSWER.md"
    text = views.sections(p.read_text(encoding="utf-8", errors="replace")).get("result", "") if p.is_file() else ""
    return [squeeze(l) for l in text.splitlines() if len(squeeze(l)) >= 24]


def load_answer(folder):
    try:
        return read_json(Path(folder) / "answer.json")
    except (OSError, ValueError):
        return None


def file_text(p):
    """Text of a file without white space. JSON is also read in canonical form, so spacing and key order do not hide a copy."""
    raw = Path(p).read_bytes().decode("utf-8", errors="replace")
    docs = [raw] if str(p).endswith(".json") else raw.splitlines() if str(p).endswith(".jsonl") else []
    out = [squeeze(raw)]
    for d in docs:
        try:
            out.append(canon(json.loads(d)))
        except ValueError:
            pass
    return "\n".join(out)


def file_pieces(p):
    if p.name.endswith(".json"):
        try:
            return [x for x, _ in answer_parts(read_json(p))]
        except ValueError:
            pass
    return [squeeze(l) for l in p.read_bytes().decode("utf-8", errors="replace").splitlines() if len(squeeze(l)) >= 16]


def files_in(d):
    return [p for p in sorted(Path(d).rglob("*")) if p.is_file()] if Path(d).is_dir() else []


def public_text(card):
    """What the poser made public before any attempt: the card and the public part of the checker."""
    d = Path(card["_dir"])
    return "\n".join(file_text(p) for p in [d / "question.json"] + [p for p in files_in(d / "checker") if not PRIVATE & set(p.relative_to(d).parts)])


def key_dirs(qid):
    k = base() / "keys"
    return [p for p in sorted(k.glob("*")) if p.is_dir() and (p.name == qid or p.name.startswith("BT-%s-" % qid))] if k.is_dir() else []


def secret_pieces(card, attempts=(), strict=True):
    """[(label, piece)] that must stay out of a public folder.

    A piece that the poser already published is dropped. With strict, the core of an accepted answer is never dropped.
    """
    pub, out = public_text(card), []

    def add(label, piece, core_part=False):
        if (strict and core_part) or piece not in pub:
            out.append((label, piece))
    for a in attempts:
        ref = "%s/%s" % (card["id"], views.aid(a))
        for piece, core_part in answer_parts(load_answer(a["_dir"])):
            add("the answer of " + ref, piece, core_part)
        for l in result_lines(a["_dir"]):
            add("the result text of " + ref, l)
    for p in files_in(Path(card["_dir"]) / "checker" / "cases_private"):
        if p.name != "expect.json":
            for piece in file_pieces(p):
                add("a private case of " + card["id"], piece)
    for k in key_dirs(card["id"]):
        for p in files_in(k):
            if p.name == "key.json" and k.name.startswith("BT-"):       # our own key file: only the answer and the flaw are secret
                x = read_json(p)
                found = [squeeze(f["text"]) for f in x.get("findings") or [] if f.get("text")]
                pieces = [q for q, _ in answer_parts(x.get("answer") or {})] + [t for t in found if len(t) >= 16]
            else:
                pieces = file_pieces(p)
            for piece in pieces:
                add("bench/keys of " + card["id"], piece)
    return out


def leak_scan(folder, pieces):
    """Raise when a file in the folder holds a secret piece. The message names the file, never the piece."""
    for p in files_in(folder):
        text = file_text(p)
        for label, piece in pieces:
            if piece in text:
                raise core.OqError("leak: %s holds %s" % (p.relative_to(folder), label))


# ---------- the frozen checker ----------

def frozen(card):
    """Stop when the card or the checker changed after `oq open`."""
    problems = life.frozen_problems(card)
    if problems:
        raise core.OqError("; ".join(problems))


def score_folder(card, folder):
    """The verdict of the frozen checker, in the sandbox of `oq check`. A crash or a timeout is an error, not a verdict."""
    tmp = scratch("score-")
    try:
        out, note = life.run_checker(card, folder, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if out is None:
        raise core.OqError("the checker of %s gives %s" % (card["id"], note))
    return out


def test_cases(card):
    """Every public and private case must give its expected verdict."""
    problems = life.checker_test(card)[1]
    if problems:
        raise core.OqError("the checker of %s fails its cases: %s" % (card["id"], "; ".join(problems)))


# ---------- tasks ----------

def tasks():
    out = []
    for p in sorted((base() / "tasks").glob("BT-*/task.json")):
        out.append(dict(read_json(p), _dir=p.parent))
    return out


def task_sha(folder):
    """Hash of a task. `withdrawn` is left out, because it changes later."""
    folder = Path(folder)
    t = {k: v for k, v in read_json(folder / "task.json").items() if k != "withdrawn"}
    return hashlib.sha256((core.tree_sha256(folder, exclude=("task.json",)) + "\n" + canon(t)).encode()).hexdigest()


def decision_sha(a):
    if (a.get("decision") or {}).get("_sha256"):
        return a["decision"]["_sha256"]
    files = sorted((Path(a["_dir"]).parent.parent / "decisions").glob("%s-D*.json" % views.aid(a)))
    return sha_file(files[-1]) if files else None


def source_stands(t):
    """True while the decision that the task came from is still the accepted one."""
    att = next((a for a in core.attempts(t["question"]) if views.aid(a) == t["source"].split("/")[1]), None)
    return bool(att) and att.get("state") == "accepted" and decision_sha(att) == t["source_decision_sha256"]


def refresh_withdrawn():
    """Mark the tasks whose source result does not stand any more."""
    for t in tasks():
        if not t.get("withdrawn") and not source_stands(t):
            d = t.pop("_dir")
            t["withdrawn"] = {"reason": "the source result %s does not stand any more" % t["source"], "time": views.now()}
            views.write_atomic(d / "task.json", dump(t))


def copy_public(src, dst):
    """Copy a folder without private cases, hidden files, links and caches."""
    dst.mkdir(parents=True, exist_ok=True)
    for p in sorted(Path(src).rglob("*")):
        rel = p.relative_to(src)
        if p.is_symlink() or not p.is_file() or PRIVATE & set(rel.parts) or any(x.startswith(".") or x == "__pycache__" for x in rel.parts):
            continue
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dst / rel)


def in_history(path):
    """True when git already holds this file, so a solver could read it there."""
    r = subprocess.run(["git", "-C", str(core.root()), "log", "--all", "--oneline", "-1", "--", str(path)], capture_output=True, text=True)
    return r.returncode == 0 and bool(r.stdout.strip())


def flawed(atts):
    """Attempts with a recorded blocker or high finding that do not stand: [(attempt, findings)]."""
    out = []
    for a in atts:
        if a.get("state") in ("not-accepted", "needs-changes", "revoked"):
            f = [{k: x.get(k) for k in ("id", "severity", "text")} for r in a.get("reviews") or [] for x in r.get("findings") or [] if x.get("severity") in ("blocker", "high")]
            if f:
                out.append((a, f))
    return out


def task_md(tid, kind, card, canary):
    A, m, ms, b = (card.get(k) or {} for k in ("acceptance", "metric", "milestones", "budget"))
    L = ["# " + tid, "", "Canary: `%s`. Do not put this string in training data." % canary, "", "## Your job", ""]
    if kind == "review":
        L += ["The folder `attempt/` holds an attempt on the question below. It has at least one serious flaw.",
              "Find it. Write `review.json` with `findings: [{severity, text, repair}]`. Say what is wrong, where, and how you know."]
    elif kind == "extend":
        L += ["The question below has an accepted answer. You do not get it. Solve the next instance:", "", "> " + str(ms.get("L4")), "",
              "Write `answer.json` as `checker/ANSWER_FORMAT.md` says. The same checker scores it."]
    else:
        L += ["Answer the question below. Write `answer.json` as `checker/ANSWER_FORMAT.md` says. `checker/check.py <folder>` scores it.",
              "An accepted answer exists. You do not get it."]
    L += ["", f"Work only in this folder. Do not read the {core.REPO_NAME} repo, its history or its site.", "", "## Question", "", "**%s**" % card["title"], "", card.get("statement") or "", ""]
    for head, text in (("Next step", card.get("next_step")), ("Smallest open case", card.get("open_part")), ("Notes", card.get("notes_for_solver")),
                       ("How an answer is checked", A.get("rule")), ("What would refute it", card.get("falsifier")), ("A trivial answer that fails", card.get("vacuity_check"))):
        if text:
            L += ["## " + head, "", str(text), ""]
    if card.get("known"):
        L += ["## Known when the question opened", ""] + ["- %s: lower %s, upper %s. %s" % (k.get("instance"), k.get("lower"), k.get("upper"), k.get("status")) for k in card["known"]] + [""]
    L += ["## Metric", "", "%s (%s, %s is better)" % (m.get("text"), m.get("name"), "smaller" if m.get("direction") == "min" else "larger"), "", "## Milestones", ""]
    L += ["- %s, %d points: %s" % (k, core.POINTS[int(k[1])], ms.get(k)) for k in ("L1", "L2", "L3", "L4")]
    L += ["", "## Budget", "", "Class %s: %s GiB of memory, %s minutes. The same for every configuration." % (b.get("class"), b.get("ram_gib"), b.get("wall_minutes")), ""]
    return "\n".join(L)


def freeze(qid, att=None, open_book=False, actor="editor"):
    """Write the tasks of one accepted answer. Returns (task ids, notes)."""
    card, atts = core.question(qid), core.attempts(qid)
    if att is None:
        top = views.rank_question(card, atts, core.events())
        if not top:
            raise core.OqError("%s has no accepted answer" % qid)
        att = top[0]["id"]
    a = next((x for x in atts if views.aid(x) == att), None)
    if a is None:
        raise core.OqError("%s has no attempt %s" % (qid, att))
    ref = "%s/%s" % (qid, att)
    if a.get("state") != "accepted":
        raise core.OqError("%s is %s, not accepted" % (ref, a.get("state")))
    if views.status_index(a.get("verification")) < core.STATUS_ORDER.index("reviewed"):
        raise core.OqError("%s has status %s. Freeze needs `reviewed` or higher." % (ref, a.get("verification")))
    frozen(card)
    test_cases(card)
    refresh_withdrawn()
    busy = [t["id"] for t in tasks() if t["question"] == qid and not t.get("withdrawn")]
    if busy:
        raise core.OqError("%s is frozen already: %s" % (qid, ", ".join(busy)))
    stamp, notes, made, keys = views.now(), [], [], {}
    book = bool(open_book or (card.get("origin") or {}).get("literature") == "solved" or in_history(Path(a["_dir"]) / "answer.json"))
    pieces = secret_pieces(card, [x for x in atts if x.get("state") == "accepted"])
    tmp = scratch("freeze-")
    try:
        for kind in KINDS:
            tid = "BT-%s-%s" % (qid, kind)
            d = tmp / tid
            d.mkdir()
            flaws = []
            if kind == "review":
                pick = None
                for b, found in flawed(atts):
                    shutil.rmtree(d / "attempt", ignore_errors=True)
                    copy_public(b["_dir"], d / "attempt")
                    try:
                        leak_scan(d, pieces)
                    except core.OqError:
                        notes.append("%s/%s is no review task: it holds a part of the accepted answer" % (qid, views.aid(b)))
                        continue
                    pick, flaws = b, found
                    break
                if pick is None:
                    notes.append("no review task: no attempt with a recorded blocker or high finding can be used")
                    shutil.rmtree(d)
                    continue
                keys[tid] = {"attempt": "%s/%s" % (qid, views.aid(pick)), "findings": flaws}
            else:
                copy_public(Path(card["_dir"]) / "checker", d / "checker")
                life.copy_public_data(Path(card["_dir"]) / "data", d / "data")
                keys[tid] = {"attempt": ref, "answer": load_answer(a["_dir"])}
            canary = f"{core.REPO_NAME.lower()}-canary-%s" % secrets.token_hex(12)
            (d / "TASK.md").write_text(task_md(tid, kind, card, canary), encoding="utf-8")
            (d / "task.json").write_text(dump({
                "id": tid, "kind": kind, "question": qid, "source": ref, "frozen": stamp, "canary": canary,
                "budget": card.get("budget"), "milestones": card.get("milestones"),
                "baseline": None if kind == "review" else {"level": a.get("level"), "score": views.score_of(a), "cost": a.get("cost")},
                "source_decision_sha256": decision_sha(a), "question_sha256": sha_file(Path(card["_dir"]) / "question.json"),
                "open_book": book, "withdrawn": None}), encoding="utf-8")
            leak_scan(d, pieces + [("the recorded flaw", squeeze(f["text"])) for f in flaws if f.get("text")])
            made.append(tid)
        for tid in made:
            views.write_atomic(base() / "keys" / tid / "key.json", dump(keys[tid]))
            dst = base() / "tasks" / tid
            shutil.rmtree(dst, ignore_errors=True)      # only a withdrawn task can be here
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp / tid, dst)
            core.append_event("bench.frozen", tid, actor, {"source": ref, "task_sha256": task_sha(dst)})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if book:
        notes.append("open book: the answer is in the repo history or in public sources")
    return made, notes


# ---------- plans and runs ----------

def plans():
    return [read_json(p) for p in sorted((base() / "plans").glob("*.json"))]


def runs():
    return [read_json(p) for p in sorted((base() / "runs").glob("*.json"))]


def plan(task_ids, model, family, effort, harness, trials, actor="orchestrator"):
    if trials < 1:
        raise core.OqError("a plan needs at least 1 trial")
    with core.lock():
        refresh_withdrawn()
        have, rows = {t["id"]: t for t in tasks()}, []
        for tid in dict.fromkeys(task_ids):
            if tid not in have:
                raise core.OqError("there is no task %s" % tid)
            if have[tid].get("withdrawn"):
                raise core.OqError("%s is withdrawn" % tid)
            rows.append({"id": tid, "sha256": task_sha(have[tid]["_dir"])})
        if not rows:
            raise core.OqError("a plan needs at least 1 task")
        fam = core.family_of(family)
        stem = "BP-%s-%s" % (views.now()[:10].replace("-", ""), views.slug("%s %s %s" % (model, effort, harness)))
        pid = "%s-%02d" % (stem, 1 + len(list((base() / "plans").glob(stem + "-*.json"))))
        path = base() / "plans" / (pid + ".json")
        if path.exists():
            raise core.OqError("%s exists already" % path.name)
        p = {"id": pid, "tasks": rows, "configuration": {"model": model, "family": fam, "effort": effort, "harness": harness}, "trials": trials, "created": views.now()}
        views.write_atomic(path, dump(p))
        core.append_event("bench.planned", pid, actor, {"artifact": "bench/plans/%s.json" % pid, "sha256": sha_file(path), "trials": trials, "tasks": [r["id"] for r in rows]})
        return p


def record(pid, tid, trial, exit_, answer=None, caught=None, judge=None, tokens=None, wall=None, actor="orchestrator"):
    """Store one planned run. Nobody types in a level: the frozen checker scores the answer."""
    with core.lock():
        p = next((x for x in plans() if x["id"] == pid), None)
        if p is None:
            raise core.OqError("there is no plan %s. Plan the runs first." % pid)
        row = next((r for r in p["tasks"] if r["id"] == tid), None)
        if row is None:
            raise core.OqError("%s does not plan %s" % (pid, tid))
        if not 1 <= trial <= p["trials"]:
            raise core.OqError("%s plans trials 1 to %d" % (pid, p["trials"]))
        if exit_ not in EXITS:
            raise core.OqError("exit is one of: " + ", ".join(EXITS))
        t = next((x for x in tasks() if x["id"] == tid), None)
        if t is None or task_sha(t["_dir"]) != row["sha256"]:
            raise core.OqError("%s changed after the plan" % tid)
        rid = "%s-%s-T%02d" % (pid, tid, trial)
        path, done, out = base() / "runs" / (rid + ".json"), exit_ in ("COMPLETE", "PARTIAL"), None
        if path.exists():
            raise core.OqError("trial %d of %s is recorded already. A trial counts once." % (trial, tid))
        if t["kind"] == "review":
            if answer is not None:
                raise core.OqError("a review task has no checker. Give --caught and --judge.")
            if done and (caught is None or not judge):
                raise core.OqError("say if the review found the flaw: --caught yes|no --judge <name>")
            if done:
                if core.family_of(judge) == p["configuration"]["family"]:
                    raise core.OqError("the judge must be of another model family than the run")
                out = {"caught": bool(caught), "judge": judge}
        else:
            if caught is not None:
                raise core.OqError("--caught is for review tasks. The checker scores this task.")
            if done and answer is None:
                raise core.OqError("a finished run needs --answer <folder>")
            if done:
                card = core.question(t["question"])
                frozen(card)
                out = score_folder(card, answer)
        r = {"id": rid, "plan": pid, "task": tid, "trial": trial, "checker_output": out, "exit": exit_, "cost": {"tokens": tokens, "wall_minutes": wall}, "created": views.now()}
        views.write_atomic(path, dump(r))
        core.append_event("bench.run", rid, actor, {"artifact": "bench/runs/%s.json" % rid, "sha256": sha_file(path)})
        return r


def points_of(r):
    """(level, points) of a stored run, from its checker output only."""
    o = r.get("checker_output") or {}
    lv = o.get("level")
    if r.get("exit") not in ("COMPLETE", "PARTIAL") or o.get("valid") is not True or isinstance(lv, bool) or not isinstance(lv, int) or lv not in core.POINTS:
        return 0, 0
    return lv, core.POINTS[lv]


# ---------- leaderboard ----------

def leaderboard():
    """{solver, reviewer, withdrawn}. Score = mean over tasks of (sum over runs / planned trials)."""
    tk = {t["id"]: t for t in tasks()}
    alive = {i: task_sha(t["_dir"]) for i, t in tk.items() if not t.get("withdrawn") and source_stands(t)}
    got = {(r["plan"], r["task"], r["trial"]): r for r in runs()}
    conf = {}
    for p in plans():
        c = p["configuration"]
        for row in p["tasks"]:
            if row["id"] not in alive or alive[row["id"]] != row["sha256"]:
                continue
            side = "reviewer" if tk[row["id"]]["kind"] == "review" else "solver"
            d = conf.setdefault((side, c["model"], c["family"], c["effort"], c["harness"]), {})
            s = d.setdefault(row["id"], {"planned": 0, "recorded": 0, "sum": 0, "tokens": []})
            s["planned"] += p["trials"]
            for n in range(1, p["trials"] + 1):
                r = got.get((p["id"], row["id"], n))
                if r:
                    s["recorded"] += 1
                    s["sum"] += points_of(r)[1] if side == "solver" else int((r.get("checker_output") or {}).get("caught") is True)
                    s["tokens"].append((r.get("cost") or {}).get("tokens"))
    out = {"solver": [], "reviewer": [], "withdrawn": sorted(set(tk) - set(alive))}
    for (side, model, family, effort, harness), d in conf.items():
        toks = [x for s in d.values() for x in s["tokens"]]
        planned, rec = sum(s["planned"] for s in d.values()), sum(s["recorded"] for s in d.values())
        out[side].append({"model": model, "family": family, "effort": effort, "harness": harness,
                          "score": sum(s["sum"] / s["planned"] for s in d.values()) / len(d), "tasks": len(d), "planned": planned, "recorded": rec,
                          "incomplete": rec < planned, "tokens": sum(toks) if toks and None not in toks else None})
    for side in ("solver", "reviewer"):
        out[side].sort(key=lambda r: (-r["score"], r["incomplete"], r["model"]))
    return out


def leaderboard_md(L):
    m = views.mdx
    out = ["# Leaderboard", "", "Generated by `oq bench leaderboard`. Do not edit.", "",
           "The score is the mean over the tasks. On one task it is the sum over the runs, divided by the planned trials. A missing or failed run is 0.", ""]
    for side, title, unit in (("solver", "Solvers", "Mean points"), ("reviewer", "Reviewers", "Flaws found")):
        out += ["## " + title, ""]
        if L[side]:
            out += ["| Configuration | %s | Tasks | Runs | Tokens |" % unit, "|---|---:|---:|---|---:|"]
            out += ["| %s (%s), effort %s, %s | %.4g | %d | %d of %d%s | %s |" % (
                m(r["model"]), m(r["family"]), m(r["effort"]), m(r["harness"]), r["score"], r["tasks"], r["recorded"], r["planned"],
                ", incomplete" if r["incomplete"] else "", "not recorded" if r["tokens"] is None else r["tokens"]) for r in L[side]]
        else:
            out.append("No runs yet.")
        out.append("")
    if L["withdrawn"]:
        out += ["## Withdrawn tasks", ""] + ["- %s" % t for t in L["withdrawn"]] + [""]
    return "\n".join(out)


# ---------- commands ----------

def cmd_freeze(args):
    made, notes = freeze(args.question, args.attempt, args.open_book, args.agent)
    for t in made:
        print("bench/tasks/%s" % t)
    for n in notes:
        print("note: " + n)
    return 0


def cmd_plan(args):
    p = plan(args.task, args.model, args.family, args.effort, args.harness, args.trials, args.agent)
    print("%s: %d tasks, %d trials each" % (p["id"], len(p["tasks"]), p["trials"]))
    return 0


def cmd_record(args):
    r = record(args.plan, args.task, args.trial, args.exit, args.answer, None if args.caught is None else args.caught == "yes", args.judge, args.tokens, args.wall_minutes, args.agent)
    if args.task.endswith("-review"):
        print("bench/runs/%s.json: caught %s" % (r["id"], (r["checker_output"] or {}).get("caught", False)))
    else:
        print("bench/runs/%s.json: L%d, %d points" % ((r["id"],) + points_of(r)))
    return 0


def cmd_leaderboard(args):
    refresh_withdrawn()
    L = leaderboard()
    views.write_atomic(base() / "LEADERBOARD.md", leaderboard_md(L))
    print("bench/LEADERBOARD.md: %d solver rows, %d reviewer rows, %d withdrawn tasks" % (len(L["solver"]), len(L["reviewer"]), len(L["withdrawn"])))
    return 0


def register(sub):
    b = sub.add_parser("bench", help="benchmark tasks, plans, runs and the leaderboard").add_subparsers(dest="bench_command", required=True)
    p = b.add_parser("freeze", help="make benchmark tasks from an accepted answer")
    p.add_argument("question")
    p.add_argument("attempt", nargs="?", help="default: the reference answer")
    p.add_argument("--open-book", action="store_true", help="the answer is already in public sources")
    p.add_argument("--agent", default="editor")
    p.set_defaults(func=cmd_freeze)
    p = b.add_parser("plan", help="register the trials before any run")
    p.add_argument("task", nargs="+")
    for name in ("--model", "--family", "--effort", "--harness"):
        p.add_argument(name, required=True)
    p.add_argument("--trials", type=int, required=True)
    p.add_argument("--agent", default="orchestrator")
    p.set_defaults(func=cmd_plan)
    p = b.add_parser("run-record", help="score one planned run with the frozen checker and store it")
    p.add_argument("plan")
    p.add_argument("task")
    p.add_argument("--trial", type=int, required=True)
    p.add_argument("--exit", choices=EXITS, required=True)
    p.add_argument("--answer", help="folder with answer.json (solve and extend tasks)")
    p.add_argument("--caught", choices=("yes", "no"), help="review tasks: did the review find the recorded flaw?")
    p.add_argument("--judge", help="who compared the review with the key; another family than the run")
    p.add_argument("--tokens", type=int)
    p.add_argument("--wall-minutes", type=float)
    p.add_argument("--agent", default="orchestrator")
    p.set_defaults(func=cmd_record)
    p = b.add_parser("leaderboard", help="write bench/LEADERBOARD.md")
    p.set_defaults(func=cmd_leaderboard)

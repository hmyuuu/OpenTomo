"""The loop: new, validate, checker-test, open, prepare, submit, check, review, decide, confirm, decline, challenge, resolve, resolve-finding, doctor."""
import json
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import core, sandbox
from .core import OqError

ALLOWED = {"attempt.json", "answer.json", "ANSWER.md", "verify.py", "verification_output.txt", "attempts_log.jsonl", "proof.md", "sources.md", "log.md"}
ALLOWED_DIRS = {"data", "trace", "lean"}
MAX_FILE, MAX_TOTAL = 20_000_000, 50_000_000
CLAIMS = ("full", "partial", "negative", "null", "reproduction")
VERDICTS = ("confirm", "confirm-with-qualifier", "narrow-claim", "needs-changes", "reject")
SEVERITIES = ("blocker", "high", "medium", "low", "info")
SECTIONS = ("Result", "Analysis", "What is not claimed", "Open ends")
PYTHONS = ("system", "quantum", "lean")
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|\bAKIA[0-9A-Z]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bBearer [A-Za-z0-9._-]{25,}")


@contextmanager
def scratch():
    base = core.root() / ".tmp"
    base.mkdir(exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="check-", dir=base))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def need(obj, where, *fields):
    missing = [f for f in fields if not isinstance(obj, dict) or obj.get(f) in (None, "", [], {})]
    return [f"{where}: missing {', '.join(missing)}"] if missing else []


def secrets_in(folder):
    out = []
    for name in core.files_in(folder):
        if SECRET.search((Path(folder) / name).read_bytes().decode("utf-8", errors="replace")):
            out.append(name)
    return out


def last_json(text):
    lines = [x for x in text.splitlines() if x.strip()]
    try:
        out = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


def next_id(folder, prefix):
    taken = [int(m.group(1)) for p in Path(folder).glob(prefix + "*") if (m := re.match(re.escape(prefix) + r"(\d{2})", p.name))]
    if max(taken, default=0) >= 99:
        raise OqError(f"no free id after {prefix}99")
    return f"{prefix}{max(taken, default=0) + 1:02d}"


def attempt(qid, aid):
    for a in core.attempts(qid):
        if a["id"] == aid:
            return a
    raise OqError(f"no attempt {qid}/{aid}")


def _slug(t):
    t = re.sub(r"[^a-z0-9]+", "-", str(t or "").lower()).strip("-")
    out = ""
    for w in t.split("-"):
        if out and len(out) + len(w) > 44:
            break
        out += ("-" if out else "") + w[:44]
    return out or "question"


# ---------- card and checker ----------

def card_problems(c):
    out = need(c, "card", "id", "slug", "title", "domain", "profile", "status", "poser", "statement", "answer_type", "acceptance", "falsifier", "metric", "milestones", "budget", "vacuity_check")
    out += need(c.get("poser"), "poser", "agent", "family", "session")
    out += need(c.get("acceptance"), "acceptance", "checker", "rule", "improvement_threshold", "python", "check_minutes", "verifier")
    out += need(c.get("metric"), "metric", "text", "name", "direction") + need(c.get("milestones"), "milestones", "L1", "L2", "L3", "L4")
    out += need(c.get("budget"), "budget", "class", "wall_minutes")
    acc = c.get("acceptance") or {}
    if not core.QID.match(str(c.get("id"))) or Path(c["_dir"]).name != f"{c.get('id')}-{c.get('slug')}":
        out.append("card: the folder name must be <id>-<slug>")
    if acc.get("python") not in PYTHONS:
        out.append("acceptance: python must be one of " + ", ".join(PYTHONS))
    if acc.get("checker") != "checker/check.py":
        out.append("acceptance: checker must be checker/check.py")
    if acc.get("verifier") not in ("required", "optional"):
        out.append("acceptance: verifier is required or optional")
    if (c.get("metric") or {}).get("direction") not in ("min", "max"):
        out.append("metric: direction is min or max")
    for i in acc.get("inputs") or []:
        if not Path(i["path"]).is_file() or core.sha_file(i["path"]) != i["sha256"]:
            out.append(f"acceptance: input changed or missing: {i['path']}")
    return out


def _run_planned_replays(card, copy, work, py_mode):
    """Two-phase isolated replay: run untrusted solver model.py in a closed=True sandbox
    containing ONLY model.py and fit_table.json (no answer.json, no bench/keys, no raw ledgers)."""
    chk_path = Path(card["_dir"]) / "checker/check.py"
    if "--plan-replay" not in chk_path.read_text(encoding="utf-8", errors="replace"):
        return None, None
    canary = Path(card["_dir"]) / "question.json"
    secs = 60 * card["acceptance"]["check_minutes"]
    fit_src = Path(card["_dir"]) / "data/fit_table.json"
    reads = [Path(card["_dir"]) / "checker"] + ([Path(card["_dir"]) / "data"] if (Path(card["_dir"]) / "data").is_dir() else [])
    code, out, err = sandbox.run([chk_path, "--plan-replay", copy], work, secs, canary, reads=reads, closed=True, python_mode=py_mode)
    plan_obj = last_json(out)
    if code != 0 or not plan_obj:
        return None, (None, f"replay plan failed: exit {code}. {err.strip()[-300:]}")
    if "valid" in plan_obj:
        lv = plan_obj.get("level")
        if not isinstance(plan_obj.get("valid"), bool) or isinstance(lv, bool) or lv not in core.POINTS or (not plan_obj["valid"] and lv):
            return None, (None, f"invalid plan verdict: {plan_obj}")
        return None, (plan_obj, plan_obj.get("message", ""))
    plan = plan_obj.get("plan")
    if not isinstance(plan, list):
        return None, (None, f"bad replay plan: {plan_obj}")
    replayed_dir = Path(work) / "replayed"
    replayed_dir.mkdir(parents=True, exist_ok=True)
    meta = {}
    for idx, item in enumerate(plan):
        rid = str(item["id"])
        rel_code = str(item["code"])
        extra_args = [str(x) for x in (item.get("args") or [])]
        src_code = (copy / rel_code).resolve()
        if not src_code.is_relative_to(copy.resolve()) or not src_code.is_file():
            meta[rid] = {"ok": False, "error": f"code file missing: {rel_code}"}
            continue
        mwork = Path(work) / f"mrun_{idx}"
        if mwork.exists():
            shutil.rmtree(mwork)
        mwork.mkdir(parents=True)
        shutil.copyfile(src_code, mwork / "model.py")
        if fit_src.is_file():
            shutil.copyfile(fit_src, mwork / "fit_table.json")
        mcode, mout, merr = sandbox.run(["-I", "model.py", "fit_table.json", "out.json", *extra_args], mwork, min(secs, 120), canary, reads=(), closed=True, python_mode=py_mode)
        out_file = mwork / "out.json"
        if mcode == 0 and not out_file.is_symlink() and out_file.is_file() and out_file.resolve().is_relative_to(mwork.resolve()) and out_file.stat().st_size <= MAX_FILE:
            shutil.copyfile(out_file, replayed_dir / f"{rid}.json")
            meta[rid] = {"ok": True}
        else:
            err_msg = "symlink output refused" if out_file.is_symlink() else (merr or mout).strip()[-300:]
            meta[rid] = {"ok": False, "exit": mcode, "error": err_msg}
    core.write_json(replayed_dir / "_meta.json", meta)
    return replayed_dir, None


def run_checker(card, folder, work):
    """Run the checker on a pristine copy. Return (verdict or None, note)."""
    core.files_in(folder)  # fail closed on symlinks before copy
    copy = Path(work) / "attempt"
    if copy.exists():
        shutil.rmtree(copy)
    shutil.copytree(folder, copy, symlinks=False)
    py_mode = (card.get("acceptance") or {}).get("python") or "system"
    replayed_dir, early = _run_planned_replays(card, copy, work, py_mode)
    if early is not None:
        return early
    cmd = [Path(card["_dir"]) / "checker/check.py", copy]
    if replayed_dir is not None:
        cmd += ["--replayed-dir", replayed_dir]
    code, out, err = sandbox.run(cmd, work, 60 * card["acceptance"]["check_minutes"], Path(card["_dir"]) / "question.json", closed=False, python_mode=py_mode)
    v = last_json(out)
    lv = (v or {}).get("level")
    if code != 0 or not v or not isinstance(v.get("valid"), bool) or isinstance(lv, bool) or lv not in core.POINTS or (not v["valid"] and lv):
        return None, f"no verdict: exit {code}. {err.strip()[-300:]}"
    return v, v.get("message", "")


def checker_test(card):
    base, rows, good, refusals = Path(card["_dir"]) / "checker", [], 0, 0
    for e in sorted(base.glob("cases/*/expect.json")) + sorted(base.glob("cases_private/*/expect.json")):
        want = core.read_json(e)
        with scratch() as tmp:
            got, note = run_checker(card, e.parent, tmp)
        ok = bool(got) and got["valid"] == want["valid"] and got["level"] == want["level"]
        good += ok and want["valid"] and want["level"] > 0
        refusals += ok and not (want["valid"] and want["level"] > 0)
        rows.append((ok, f"{e.parent.parent.name}/{e.parent.name}", note))
    problems = [f"case {n}: {note}" for ok, n, note in rows if not ok]
    if not (base / "ANSWER_FORMAT.md").is_file():
        problems.append("ANSWER_FORMAT.md is missing")
    if good < 1 or refusals < 4:
        problems.append(f"need 1 good case and 4 refusals, have {good} and {refusals}")
    return rows, problems


def frozen_problems(card):
    p = Path(card["_dir"]) / "FROZEN.json"
    e = core.opened_event(card, core.events())
    if not e or not p.is_file():
        return [f"{card['id']} is not open"]
    f, out = core.read_json(p), []
    if core.sha_file(p) != e["data"]["sha256"]:
        out.append("FROZEN.json changed")
    if core.sha_file(p.parent / "question.json") != f["question_sha256"]:
        out.append("question.json changed after opening")
    if core.tree_sha256(p.parent / "checker") != f["checker_sha256"]:
        out.append("checker/ changed after opening")
    return out


def cmd_new(args):
    """Create a new proposed question card starting at <PREFIX>-900001 (9xxxxx convention)."""
    with core.lock():
        cards = core.questions()
        qid = core.next_new_qid(cards)
        slug = _slug(args.title)
        folder = core.root() / "questions" / f"{qid}-{slug}"
        if folder.exists():
            raise OqError(f"{folder.name} exists already")
        hw = args.hardware or "none"
        card = {
            "id": qid, "slug": slug, "title": args.title, "domain": args.domain, "profile": args.profile,
            "status": "hold-hardware" if hw == "needs-run" else "proposed", "priority": args.priority,
            "origin": {"legacy_id": None, "collection": f"{core.REPO_NAME} new proposal", "source": args.source, "literature": args.literature},
            "poser": None, "statement": args.statement, "next_step": None, "open_part": None, "known": [],
            "answer_type": None,
            "acceptance": {"checker": None, "rule": None, "upper_certificate": None, "lower_certificate": None, "improvement_threshold": None, "python": args.python, "check_minutes": 10},
            "falsifier": None, "metric": None, "milestones": None, "budget": None, "hardware": hw, "vacuity_check": None,
            "notes_for_solver": None, "related": [], "legacy_results": [], "refs": [],
        }
        core.write_json(folder / "question.json", card)
        core.append_event("question.proposed", qid, args.agent, {"title": args.title, "domain": args.domain})
    print(f"{qid} proposed: {folder.name}")


def cmd_validate(args):
    cards = [core.question(args.question)] if args.question else [c for c in core.questions() if c["state"] not in ("proposed", "hold-hardware")]
    bad = 0
    for c in cards:
        problems = card_problems(c)
        bad += bool(problems)
        print(f"{c['id']}  " + ("ready" if not problems else "\n  ".join(["not ready", *problems])))
    return 1 if bad else 0


def cmd_checker_test(args):
    rows, problems = checker_test(core.question(args.question))
    for ok, name, note in rows:
        print(f"{'ok  ' if ok else 'FAIL'}  {name}  {note}")
    if problems:
        raise OqError("; ".join(problems))
    print(f"{len(rows)} cases, all as expected")


def user_only(args):
    if args.by != "user" or not (args.approval or "").strip():
        raise OqError("only the user can do this: --by user --approval \"<the user's words>\"")


def cmd_open(args):
    user_only(args)
    card = core.question(args.question)
    if card["state"] != "proposed":
        raise OqError(f"{card['id']} is {card['state']}, not proposed")
    problems = card_problems(card) or checker_test(card)[1]
    if problems:
        raise OqError("not ready to open: " + "; ".join(problems))
    d = Path(card["_dir"])
    with core.lock():
        core.write_json(d / "FROZEN.json", {"question_sha256": core.sha_file(d / "question.json"), "checker_sha256": core.tree_sha256(d / "checker"), "approver": "user", "approval": args.approval, "time": core.now()})
        core.log_file("question.opened", card["id"], "user", d / "FROZEN.json", approval=args.approval)
    print(f"{card['id']} is open. The card and the checker are frozen.")


def copy_public_data(src_data, dst_data):
    """Copy safe public data files to solver workdir, excluding generator scripts, private files, hidden files, and symlinks."""
    src_data, dst_data = Path(src_data), Path(dst_data)
    if not src_data.is_dir():
        return
    for name in core.files_in(src_data):
        parts = name.split("/")
        base = parts[-1]
        if any(p.startswith(".") for p in parts) or base.startswith("make_") or "_private" in name or base.endswith(".py"):
            continue
        dst = dst_data / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_data / name, dst)


def cmd_prepare(args):
    card, dst = core.question(args.question), Path(args.dir)
    if frozen_problems(card):
        raise OqError("; ".join(frozen_problems(card)))
    if dst.exists() and any(dst.iterdir()):
        raise OqError(f"{dst} is not empty")
    src = Path(card["_dir"])
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("question.json", "checker/ANSWER_FORMAT.md", "checker/check.py"):
        shutil.copy2(src / name, dst / Path(name).name)
    if (src / "checker/cases").is_dir():
        shutil.copytree(src / "checker/cases", dst / "given/cases", symlinks=False)
    copy_public_data(src / "data", dst / "given/data")
    shutil.copy2(core.REPO / "RULES.md", dst / "RULES.md")
    print(f"work folder: {dst}")


# ---------- attempt ----------

def attempt_problems(folder, card):
    """Files, sections and fields. Used by submit and again by check."""
    folder, out = Path(folder), []
    must = ["attempt.json", "answer.json", "ANSWER.md", "attempts_log.jsonl"]
    if card["acceptance"]["verifier"] == "required":
        must += ["verify.py", "verification_output.txt"]
    out += [f"missing file {n}" for n in must if not (folder / n).is_file()]
    if out:
        return out
    a = core.read_json(folder / "attempt.json")
    out += need(a, "attempt.json", "question", "agent", "claim_type", "addresses", "exit", "created") + need(a.get("agent"), "agent", "name", "model", "family", "session")
    if out:
        return out
    if a["question"] != card["id"]:
        out.append(f"attempt.json names {a['question']}, not {card['id']}")
    if a["agent"]["family"] != core.family_of(a["agent"]["model"]):
        out.append("the family does not fit the model")
    if a["claim_type"] not in CLAIMS:
        out.append("claim_type is one of: " + ", ".join(CLAIMS))
    if a.get("claimed_level") not in core.POINTS or isinstance(a.get("claimed_level"), bool):
        out.append("claimed_level is 0 to 4")
    if a["exit"] not in ("COMPLETE", "PARTIAL"):
        out.append(f"exit is {a['exit']}: this attempt cannot be submitted")
    text = (folder / "ANSWER.md").read_text(encoding="utf-8")
    out += [f"ANSWER.md has no section '## {s}'" for s in SECTIONS if not re.search(rf"^## {re.escape(s)}\s*$", text, re.M)]
    return out


def cmd_submit(args):
    card, src = core.question(args.question), Path(args.dir)
    if frozen_problems(card):
        raise OqError("; ".join(frozen_problems(card)))
    given = {"question.json", "ANSWER_FORMAT.md", "check.py", "RULES.md"}
    names, total = [], 0
    for n in core.files_in(src):
        top = n.split("/")[0]
        if n in given or top == "given":
            continue
        if any(part.startswith(".") for part in n.split("/")) or not (n in ALLOWED or ("/" in n and top in ALLOWED_DIRS)):
            raise OqError(f"this file does not belong in an attempt: {n}")
        size = (src / n).stat().st_size
        total += size
        if size > MAX_FILE or total > MAX_TOTAL:
            raise OqError(f"the attempt is too large at {n}")
        names.append(n)
    problems = attempt_problems(src, card)
    if problems:
        raise OqError("; ".join(problems))
    # Fail closed on secrets before sealing files into the repository
    leaks = [n for n in names if SECRET.search((src / n).read_bytes().decode("utf-8", errors="replace"))]
    if leaks:
        raise OqError("attempt refused: key or token pattern in " + ", ".join(leaks))
    a = core.read_json(src / "attempt.json")
    if a["agent"]["session"] == card["poser"]["session"]:
        raise OqError("the poser of a question cannot solve it")
    with core.lock():
        before = core.attempts(card["id"])
        ids = {x["id"]: x for x in before}
        pending = [x["id"] for x in before if x["state"] == "needs-changes" and (x["agent"]["session"] == a["agent"]["session"] or x["agent"]["family"] == a["agent"]["family"])]
        if a.get("revises") and a["revises"] not in ids:
            raise OqError(f"revises names no attempt: {a['revises']}")
        if pending and a.get("revises") not in pending and not a.get("new_approach"):
            raise OqError(f"{', '.join(pending)} waits for changes: set revises, or give new_approach with a reason")
        base = Path(card["_dir"]) / "attempts"
        aid = next_id(base, "A")
        dst = base / aid
        for n in names:
            (dst / n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / n, dst / n)
        seal = core.write_seal(dst)
        core.log_file("attempt.submitted", f"{card['id']}/{aid}", a["agent"]["name"], dst / "SHA256SUMS", family=a["agent"]["family"])
    print(f"{card['id']}/{aid} submitted, seal {seal[:12]}")


def largest(answer):
    return max(answer, key=lambda k: len(json.dumps(answer[k])))


def changed(x):
    """The same value with one leaf changed: the middle one of each list or object on the way down."""
    if isinstance(x, dict) and x:
        k = sorted(x)[len(x) // 2]
        return {**x, k: changed(x[k])}
    if isinstance(x, list) and x:
        i = len(x) // 2
        return x[:i] + [changed(x[i])] + x[i + 1:]
    if isinstance(x, bool):
        return not x
    if isinstance(x, (int, float)):
        return x + 1
    if isinstance(x, str) and x:
        i = len(x) // 2
        return x[:i] + ("3" if x[i] != "3" else "7") + x[i + 1:]
    return "changed"


def check_items(card, a, tmp):
    """Return (items, checker verdict, replayed). An item is {name, ok, note}; ok None means a tool or checker fault."""
    items, d = [], a["_dir"]

    def add(name, ok, note=""):
        items.append({"name": name, "ok": ok, "note": note})
        return ok
    bad = core.seal_problems(d)
    good = add("seal", not bad, "; ".join(bad) or a["seal"][:12])
    bad = attempt_problems(d, card) if good else ["not tested"]
    good = add("files", not bad, "; ".join(bad) or "all files, sections and fields are there") and good
    bad = frozen_problems(card)
    good = add("frozen checker", not bad, "; ".join(bad) or "same hash as when the question was opened") and good
    leaks = secrets_in(d)
    good = add("no secrets", not leaks, ", ".join(leaks) or "no key or token pattern") and good
    if not good:
        return items, None, False
    answer = core.read_json(d / "answer.json")
    fam, revises = (a.get("agent") or {}).get("family"), a.get("revises")
    twins = [
        x["id"] for x in core.attempts(card["id"])
        if x["id"] < a["id"]
        and core.canonical(core.read_json(x["_dir"] / "answer.json")) == core.canonical(answer)
        and not (
            x["id"] == revises
            and x.get("state") in ("check-failed", "needs-changes")
            and fam
            and (x.get("agent") or {}).get("family") == fam
        )
    ]
    add("duplicate", not twins or a["claim_type"] == "reproduction", f"same answer as {', '.join(twins)}" if twins else "no earlier attempt has this answer")
    replayed = False
    py_mode = (card.get("acceptance") or {}).get("python") or "system"
    if (d / "verify.py").is_file():
        work = tmp / "solver"
        shutil.copytree(d, work, symlinks=False)
        copy_public_data(Path(card["_dir"]) / "data", work / "given/data")
        code, out, err = sandbox.run(["verify.py"], work, 60 * card["acceptance"]["check_minutes"], Path(card["_dir"]) / "question.json", [i["path"] for i in card["acceptance"].get("inputs") or []], python_mode=py_mode)
        v, stored = last_json(out), last_json((d / "verification_output.txt").read_text(encoding="utf-8")) if (d / "verification_output.txt").is_file() else None
        replayed = code == 0 and bool(v) and v.get("valid") is True and v == stored
        note = "the author's own check runs again and gives the stored verdict" if replayed else f"exit {code}, replay {v}, stored {stored}. {err.strip()[-200:]}"
        add("replay", replayed or card["acceptance"]["verifier"] == "optional", note)
    verdict, note = run_checker(card, d, tmp)
    add("checker", None if verdict is None else verdict["valid"], note)
    if not verdict or not verdict["valid"]:
        return items, verdict, replayed
    controls = [("empty answer", {})]
    if isinstance(answer, dict) and answer:
        controls += [("largest field removed", {k: v for k, v in answer.items() if k != largest(answer)}), ("one value changed", changed(answer))]
    for name, value in controls:
        fake = tmp / "control"
        if fake.exists():
            shutil.rmtree(fake)
        shutil.copytree(d, fake, symlinks=False)
        core.write_json(fake / "answer.json", value)
        got, note = run_checker(card, fake, tmp)
        if got is None:
            add(f"control: {name}", None, note)
            continue
        ok = not got["valid"] if name == "empty answer" else True
        if name == "largest field removed" and verdict["level"] >= 1:
            ok = not got["valid"] or got["level"] < verdict["level"]
        add(f"control: {name}", ok, ("refused: " if not got["valid"] else f"accepted at L{got['level']}: ") + note)
    return items, verdict, replayed


def cmd_check(args):
    card, a = core.question(args.question), attempt(args.question, args.attempt)
    error = None
    with scratch() as tmp:
        try:
            items, verdict, replayed = check_items(card, a, tmp)
        except OqError as exc:
            items, verdict, replayed, error = [{"name": "tool", "ok": None, "note": str(exc)}], None, False, str(exc)
    oks = [i["ok"] for i in items]
    result = "fail" if False in oks else "error" if error or None in oks else "pass"
    with core.lock():
        base = Path(card["_dir"]) / "checks"
        name = next_id(base, a["id"] + "-K")
        core.write_json(base / f"{name}.json", {"attempt": a["id"], "attempt_seal": a["seal"], "result": result, "replayed": replayed, "verdict": verdict, "items": items, "created": core.now()})
        core.log_file("attempt.checked", f"{card['id']}/{a['id']}", "oq", base / f"{name}.json", result=result)
    for i in items:
        print(f"{ {True: 'ok   ', False: 'FAIL ', None: 'ERROR'}[i['ok']] } {i['name']}: {i['note']}")
    print(f"{card['id']}/{name}: {result}" + (f", L{verdict['level']}, score {verdict['score']}" if verdict and verdict["valid"] else ""))
    return 0 if result == "pass" else 1


# ---------- review, decision, challenges ----------

def review_problems(r, a, card):
    out = need(r, "review.json", "reviewer", "verdict", "recomputed", "created") + need(r.get("reviewer"), "reviewer", "name", "model", "family", "session")
    if out:
        return out
    who = r["reviewer"]
    if who["family"] != core.family_of(who["model"]):
        out.append("the family does not fit the model")
    if who["family"] == a["agent"]["family"]:
        out.append(f"the reviewer is of the author's family ({who['family']})")
    if who["session"] == a["agent"]["session"]:
        out.append("the author cannot review the own attempt")
    if r.get("attempt") != a["id"] or r.get("attempt_seal") != a["seal"]:
        out.append("the review does not name this sealed attempt")
    if r["verdict"] not in VERDICTS:
        out.append("verdict is one of: " + ", ".join(VERDICTS))
    if r.get("level_confirmed") not in core.POINTS or r.get("grade_proposed") not in ("A", "B", "C"):
        out.append("level_confirmed is 0 to 4, grade_proposed is A, B or C")
    if any(f.get("severity") not in SEVERITIES or f.get("status") not in ("open", "closed") or not f.get("text") for f in r.get("findings") or []):
        out.append("a finding needs text, a known severity and a status")
    rows = r["recomputed"] if isinstance(r["recomputed"], list) else []
    if any(not isinstance(x, dict) or not isinstance(x.get("agrees"), bool) or not x.get("claim") or not x.get("method") for x in rows):
        out.append("a recomputed row needs claim, method and agrees")
    elif str(r["verdict"]).startswith("confirm") and (not any(x.get("decisive") and x["agrees"] for x in rows) or not all(x["agrees"] for x in rows)):
        out.append("a confirming review needs a decisive recomputation that agrees, and none that disagrees")
    if not a["check"] or a["check"]["result"] != "pass":
        out.append("the latest check did not pass")
    return out


def cmd_review(args):
    card, a, src = core.question(args.question), attempt(args.question, args.attempt), Path(args.dir)
    r = core.read_json(src / "review.json")
    problems = review_problems(r, a, card)
    if not (src / "REVIEW.md").is_file():
        problems.append("REVIEW.md is missing")
    if problems:
        raise OqError("review refused: " + "; ".join(problems))
    with core.lock():
        base = Path(card["_dir"]) / "reviews"
        name = next_id(base, a["id"] + "-R")
        dst = base / name
        dst.mkdir(parents=True)
        for i, f in enumerate(r.get("findings") or [], 1):
            f["id"] = f"{card['id']}/{a['id']}/{name.split('-')[1]}/F{i:02d}"
        core.write_json(dst / "review.json", r)
        for n in ("REVIEW.md", "recompute.py", "recompute_output.txt"):
            if (src / n).is_file() and not (src / n).is_symlink():
                shutil.copyfile(src / n, dst / n)
        if secrets_in(dst):
            shutil.rmtree(dst)
            raise OqError("review refused: it holds a key or token pattern")
        core.write_seal(dst)
        core.log_file("review.added", f"{card['id']}/{a['id']}", r["reviewer"]["name"], dst / "SHA256SUMS", verdict=r["verdict"], family=r["reviewer"]["family"])
    print(f"{card['id']}/{name}: {r['verdict']}, L{r['level_confirmed']}")


def outcome(verdicts, items, level, grade, round_):
    """The decision table of RULES.md. Order-independent over reviews; supports fast L1-L2 checker acceptance."""
    if not verdicts:
        if all(i["ok"] for i in items) and 1 <= level <= 2 and grade != "A":
            return "accepted", "L1-L2 fast checker acceptance (no review yet)"
        return "waiting-user", "requires opposite-family review before acceptance"
    yes = [v for v in verdicts if v.startswith("confirm")]
    if all(v == "reject" for v in verdicts):
        return "not-accepted", "every review rejects it"
    if yes and len(yes) < len(verdicts):
        return "waiting-user", "the reviews disagree"
    if not yes:
        return ("needs-changes", "the review asks for changes") if round_ == 1 else ("waiting-user", "the second round did not settle it")
    if not all(i["ok"] for i in items):
        return "needs-changes", "not every condition holds"
    if level >= 3 or grade == "A":
        return "waiting-user", "the four conditions hold; this level or grade needs the user"
    return "accepted", "the four conditions hold"


def cmd_decide(args):
    with core.lock():
        card, a = core.question(args.question), attempt(args.question, args.attempt)
        if a["state"] not in ("checked", "waiting-user", "revoked", "needs-changes"):
            raise OqError(f"{a['id']} is {a['state']}: nothing to decide")
        if a.get("upheld_challenge"):
            raise OqError(f"{a['id']} was revoked by an upheld challenge; a repair must be a new attempt")
        if core.seal_problems(a["_dir"]) or frozen_problems(card):
            raise OqError("; ".join(core.seal_problems(a["_dir"]) + frozen_problems(card)))
        if not a["check"] or a["check"]["result"] != "pass":
            raise OqError(f"{a['id']} has no passing check")
        others = {x["id"]: x for x in core.attempts(card["id"])}
        rs = a["reviews"]
        chk_level = a["check"]["verdict"]["level"]
        if not rs:
            if not (1 <= chk_level <= 2):
                raise OqError(f"{a['id']} is at L{chk_level} with 0 reviews: L3-L4 and L0 require an opposite-family review")
            yes = []
            level = chk_level
            grade = "C" if core.is_reproduction(card, a) else "B"
            machine = a["check"]["verdict"].get("machine_verified") is True
            verification = "machine-verified" if machine else "replayed"
        else:
            yes = [r for r in rs if r["verdict"].startswith("confirm")]
            level = min([chk_level, *(r["level_confirmed"] for r in yes or rs)])
            grade = max(r["grade_proposed"] for r in yes or rs)
            if core.is_reproduction(card, a):
                grade = "C"
            machine = a["check"]["verdict"].get("machine_verified") is True and bool(yes) and all(r.get("machine_verified") is True for r in yes)
            if level == 4 and not machine:
                level = 3  # RULES.md: L4 requires machine-verified
            verification = "machine-verified" if machine else "reviewed"
        items = core.conditions(a, level_hint=level, grade_hint=grade)
        round_, seen = 1, a
        while seen.get("revises") in others and round_ < 9:
            seen, round_ = others[seen["revises"]], round_ + 1
        ref = max((x for x in others.values() if x["state"] == "accepted" and x["id"] != a["id"]), key=lambda x: x["level"], default=None)
        result, reason = outcome([r["verdict"] for r in rs], items, level, grade, round_)
        credit_eligible = result == "accepted" or (result == "waiting-user" and all(i["ok"] for i in items))
        gained = 0 if core.is_reproduction(card, a) or not credit_eligible else max(0, core.POINTS[level] - (core.POINTS[ref["level"]] if ref else 0))
        base = Path(card["_dir"]) / "decisions"
        name = next_id(base, a["id"] + "-D")
        core.write_json(base / f"{name}.json", {
            "attempt": a["id"], "outcome": result, "reason": reason, "rule_items": items, "grade": grade, "level": level, "verification": verification,
            "qualifiers": [q for r in yes for q in r.get("qualifiers") or []], "seal": a["seal"], "check_used": a["check"]["id"], "reviews_used": [r["id"] for r in rs], "round": round_,
            "reference": ref and {"attempt": ref["id"], "seal": ref["seal"], "level": ref["level"], "score": ref["check"]["verdict"]["score"]}, "score": a["check"]["verdict"]["score"],
            "points_gained": gained, "rules_sha256": core.sha_file(core.REPO / "RULES.md"), "created": core.now()})
        core.log_file("decision.made", f"{card['id']}/{a['id']}", "oq", base / f"{name}.json", outcome=result, level=level)
    for i in items:
        print(f"{'ok  ' if i['ok'] else 'FAIL'}  {i['name']}")
    print(f"{card['id']}/{name}: {result} ({reason}), grade {grade}, L{level}, {gained:+d} points")


def cmd_confirm(args):
    user_only(args)
    with core.lock():
        card, a = core.question(args.question), attempt(args.question, args.attempt)
        if core.seal_problems(a["_dir"]) or frozen_problems(card):
            raise OqError("; ".join(core.seal_problems(a["_dir"]) + frozen_problems(card)))
        if a["state"] != "waiting-user" or not all(i["ok"] for i in core.conditions(a)):
            raise OqError(f"{a['id']} is {a['state']}; it needs waiting-user and the four conditions")
        core.append_event("user.confirmed", f"{args.question}/{a['id']}", "user", {"decision": a["decision"]["id"], "decision_sha256": a["decision"]["_sha256"], "approval": args.approval})
    print(f"{args.question}/{a['id']} is accepted, human-confirmed")


def cmd_decline(args):
    if args.by != "user" or not (args.reason or "").strip():
        raise OqError("only the user can decline: --by user --to needs-changes|not-accepted --reason \"...\"")
    if args.to not in ("needs-changes", "not-accepted"):
        raise OqError("--to must be needs-changes or not-accepted")
    with core.lock():
        a = attempt(args.question, args.attempt)
        if a["state"] != "waiting-user" or not a.get("decision"):
            raise OqError(f"{a['id']} is {a['state']}; decline applies only to waiting-user")
        core.append_event("user.declined", f"{args.question}/{a['id']}", "user", {"decision": a["decision"]["id"], "decision_sha256": a["decision"]["_sha256"], "to": args.to, "reason": args.reason})
    print(f"{args.question}/{a['id']} declined -> {args.to}")


def cmd_challenge(args):
    with core.lock():
        card, a = core.question(args.question), attempt(args.question, args.attempt)
        if args.by == a["agent"]["name"]:
            raise OqError("the attempt author cannot challenge their own attempt")
        if not (args.text or "").strip():
            raise OqError("--text is required")
        base = Path(card["_dir"]) / "challenges"
        cid = next_id(base, "C")
        path = base / f"{cid}.json"
        target = f"{card['id']}/{a['id']}"
        core.write_json(path, {"id": cid, "target": target, "target_seal": a["seal"], "challenger": args.by, "text": args.text, "evidence": args.evidence or "", "created": core.now()})
        core.log_file("challenge.opened", f"{card['id']}/{cid}", args.by, path, target=target)
    print(f"{card['id']}/{cid} opened against {target}")


def cmd_resolve(args):
    if args.by != "user" or not (args.reason or "").strip():
        raise OqError("only the user rules on challenges: --by user --as upheld|dismissed --reason \"...\"")
    if args.ruling not in ("upheld", "dismissed"):
        raise OqError("--as must be upheld or dismissed")
    with core.lock():
        card = core.question(args.question)
        p = Path(card["_dir"]) / "challenges" / f"{args.challenge}.json"
        if not p.is_file():
            raise OqError(f"no challenge {card['id']}/{args.challenge}")
        c = core.read_json(p)
        core.append_event("challenge.resolved", f"{card['id']}/{args.challenge}", "user", {"as": args.ruling, "target": c.get("target"), "reason": args.reason})
    print(f"{card['id']}/{args.challenge} resolved as {args.ruling}")


def cmd_resolve_finding(args):
    m = re.fullmatch(rf"({re.escape(core.ID_PREFIX)}-(?:\d{{4}}|9\d{{4,5}}))/(A\d{{2}})/(R\d{{2}})/(F\d{{2}})", args.finding)
    if not m:
        raise OqError(f"finding id must be {core.ID_PREFIX}-NNNN/Ann/Rnn/Fnn")
    qid, aid = m.group(1), m.group(2)
    if not (args.evidence or "").strip():
        raise OqError("--evidence is required")
    with core.lock():
        a = attempt(qid, aid)
        if args.by == a["agent"]["name"]:
            raise OqError("the attempt author cannot close a finding on their own attempt")
        found = any(f.get("id") == args.finding for r in a["reviews"] for f in r.get("findings") or [])
        if not found:
            raise OqError(f"no finding {args.finding}")
        core.append_event("finding.resolved", args.finding, args.by, {"evidence": args.evidence})
    print(f"{args.finding} closed by {args.by}")


# ---------- doctor ----------

def doctor():
    """Every problem in the repository, as text."""
    out, base = [], core.root()
    try:
        log = core.events()
    except OqError as exc:
        return [str(exc)]
    r = subprocess.run(["git", "-C", str(base), "show", "HEAD:./ledger/events.jsonl"], capture_output=True, text=True)
    if r.returncode == 0 and (base / "ledger/events.jsonl").is_file() and not (base / "ledger/events.jsonl").read_text(encoding="utf-8").startswith(r.stdout):
        out.append("the event log lost or changed lines that are committed in git")
    named = {}
    for e in log:
        if isinstance(e["data"], dict) and e["data"].get("artifact"):
            named[e["data"]["artifact"]] = e["data"]["sha256"]
    for name, digest in named.items():
        if not (base / name).is_file():
            out.append(f"{name} is in the event log but is gone")
        elif core.sha_file(base / name) != digest:
            out.append(f"{name} changed after it was logged")
    for c in core.questions():
        d = Path(c["_dir"])
        if core.opened_event(c, log) or (d / "FROZEN.json").exists():
            out += [f"{c['id']}: {p}" for p in frozen_problems(c)]
        for p in [*d.glob("attempts/*/SHA256SUMS"), *d.glob("reviews/*/SHA256SUMS")]:
            out += [f"{core.rel(p.parent)}: {x}" for x in core.seal_problems(p.parent)]
        for p in [*d.glob("attempts/A*"), *d.glob("reviews/*")]:
            if core.rel(p / "SHA256SUMS") not in named:
                out.append(f"{core.rel(p)} is not in the event log")
            out += [f"{core.rel(p)}/{n} holds a key or token pattern" for n in secrets_in(p)]
        out += [f"{core.rel(p)} is not in the event log" for p in [*d.glob("checks/*.json"), *d.glob("decisions/*.json"), *d.glob("challenges/*.json")] if core.rel(p) not in named]
        for a in core.attempts(c["id"]):
            out += [f"{c['id']}/{r['id']}: reviewer is of the author's family" for r in a["reviews"] if r["reviewer"]["family"] == a["agent"]["family"]]
            if a["state"] == "revoked":
                out.append(f"{c['id']}/{a['id']} was accepted and no longer meets the four conditions")
    return out


def cmd_doctor(args):
    problems = doctor()
    for p in problems:
        print("PROBLEM ", p)
    if problems:
        return 1
    log = core.events()
    acts = [e for e in log if e["actor"] == "user"]
    print(f"clean: {len(core.questions())} questions, {len(log)} events")
    for e in acts:
        print(f"user action, please check that it was you: {e['utc']} {e['kind']} {e['ref']}: {e['data'].get('approval') or e['data'].get('reason')}")


def register(sub):
    def add(name, func, text, *names):
        p = sub.add_parser(name, help=text)
        for n in names:
            p.add_argument(n)
        p.set_defaults(func=func)
        return p
    pn = add("new", cmd_new, f"propose a new open question starting at {core.ID_PREFIX}-900001", "title")
    pn.add_argument("--domain", required=True)
    pn.add_argument("--profile", required=True)
    pn.add_argument("--statement", required=True)
    pn.add_argument("--hardware", default="none")
    pn.add_argument("--python", default="system", choices=PYTHONS)
    pn.add_argument("--priority", type=int, default=2)
    pn.add_argument("--source", default=None)
    pn.add_argument("--literature", default="open")
    pn.add_argument("--agent", default="proposer")
    add("validate", cmd_validate, "is the card complete enough to open?").add_argument("question", nargs="?")
    add("checker-test", cmd_checker_test, "run every checker case", "question")
    for name, func, text, names in (("open", cmd_open, "freeze the card and the checker (user only)", ["question"]), ("confirm", cmd_confirm, "confirm a result that waits for the user", ["question", "attempt"])):
        p = add(name, func, text, *names)
        p.add_argument("--by", required=True)
        p.add_argument("--approval", required=True)
    pd = add("decline", cmd_decline, "decline a waiting-user attempt (user only)", "question", "attempt")
    pd.add_argument("--by", required=True)
    pd.add_argument("--to", required=True, choices=("needs-changes", "not-accepted"))
    pd.add_argument("--reason", required=True)
    pc = add("challenge", cmd_challenge, "open a challenge against an attempt", "question", "attempt")
    pc.add_argument("--by", required=True)
    pc.add_argument("--text", required=True)
    pc.add_argument("--evidence", default="")
    pr = add("resolve", cmd_resolve, "rule on a challenge (user only)", "question", "challenge")
    pr.add_argument("--as", dest="ruling", required=True, choices=("upheld", "dismissed"))
    pr.add_argument("--by", required=True)
    pr.add_argument("--reason", required=True)
    pf = add("resolve-finding", cmd_resolve_finding, "close an open review finding", "finding")
    pf.add_argument("--by", required=True)
    pf.add_argument("--evidence", required=True)
    add("prepare", cmd_prepare, "make a clean work folder for a solver", "question", "dir")
    add("submit", cmd_submit, "seal an attempt", "question", "dir")
    add("check", cmd_check, "run the machine check in the sandbox", "question", "attempt")
    add("review", cmd_review, "add a review by another model family", "question", "attempt", "dir")
    add("decide", cmd_decide, "apply the decision rule", "question", "attempt")
    add("doctor", cmd_doctor, "test the whole repository")

"""Core of `oq`: paths, hashing, the event log, and the state of every question and attempt.

State is derived. A check, a review or a decision counts only when the event log names that file with its exact sha256.
"""
import fcntl
import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
POINTS = {0: 0, 1: 10, 2: 20, 3: 50, 4: 100}
STATUS_ORDER = ["self-reported", "replayed", "reviewed", "machine-verified", "human-confirmed"]
FAMILIES = {"anthropic": ("claude", "fable", "opus", "sonnet", "haiku", "anthropic"), "openai": ("codex", "gpt", "openai"),
            "google": ("gemini", "google"), "moonshot": ("kimi", "moonshot"), "xai": ("grok", "xai"), "human": ("human", "user")}
REPO_NAME = 'OpenTomo'
ID_PREFIX = 'OT'
QID = re.compile(rf"{ID_PREFIX}-(?:\d{{4}}|9\d{{4,5}})\Z")
AID = re.compile(r"A\d{2}\Z")


class OqError(Exception):
    """A message for the user."""


def root():
    return Path(os.environ["OQ_ROOT"]).resolve() if os.environ.get("OQ_ROOT") else REPO


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OqError(f"cannot read {path}: {exc}") from exc


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def files_in(path):
    """Relative names of all files, sorted. A symlink is an error: it could point outside the package."""
    out = []
    for p in sorted(Path(path).rglob("*")):
        if p.is_symlink():
            raise OqError(f"symlink is not allowed: {p}")
        if p.is_file() and "__pycache__" not in p.parts:
            out.append(p.relative_to(path).as_posix())
    return sorted(out)


def tree_sha256(path, exclude=()):
    h = hashlib.sha256()
    for name in files_in(path):
        if name not in exclude:
            h.update(f"{name}\0{sha_file(Path(path) / name)}\n".encode())
    return h.hexdigest()


def family_of(x):
    low = str(x or "").lower()
    if low in FAMILIES:
        return low
    hits = {fam for fam, words in FAMILIES.items() if any(w in low for w in words)}
    if len(hits) != 1:
        raise OqError(f"unknown model family: {x!r}")
    return hits.pop()


def next_new_qid(cards):
    """Newly added / spawned open questions start at <PREFIX>-900001 (9xxxxx convention)."""
    nums = [int(c["id"].split("-", 1)[1]) for c in cards if QID.match(str(c.get("id", ""))) and int(c["id"].split("-", 1)[1]) >= 900001]
    return f"{ID_PREFIX}-{max(nums, default=900000) + 1:06d}"


# ---------- seal ----------

def write_seal(folder):
    folder = Path(folder)
    lines = [f"{sha_file(folder / n)}  {n}\n" for n in files_in(folder) if n != "SHA256SUMS"]
    (folder / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")
    return sha_file(folder / "SHA256SUMS")


def seal_problems(folder):
    folder, want = Path(folder), {}
    try:
        for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            want[name] = digest
        have = [n for n in files_in(folder) if n != "SHA256SUMS"]
    except (OSError, ValueError, OqError) as exc:
        return [f"seal cannot be read: {exc}"]
    out = [f"not in the seal: {n}" for n in have if n not in want] + [f"missing: {n}" for n in want if n not in have]
    return out + [f"changed: {n}" for n in have if n in want and sha_file(folder / n) != want[n]]


# ---------- event log ----------

_depth = 0


@contextmanager
def lock():
    """One writer at a time. Nested use in one process is fine."""
    global _depth
    if _depth:
        _depth += 1
        try:
            yield
        finally:
            _depth -= 1
        return
    folder = root() / "ledger"
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        _depth = 1
        try:
            yield
        finally:
            _depth = 0


def parse_events(text):
    out, prev = [], "0" * 64
    for i, line in enumerate(text.splitlines(), 1):
        try:
            e = json.loads(line)
            body = {k: v for k, v in e.items() if k != "hash"}
            good = e["seq"] == i and e["prev"] == prev and e["hash"] == hashlib.sha256(canonical(body)).hexdigest()
        except (ValueError, KeyError, TypeError):
            good = False
        if not good:
            raise OqError(f"the event log is broken at line {i}")
        out.append(e)
        prev = e["hash"]
    return out


def events():
    path = root() / "ledger" / "events.jsonl"
    return parse_events(path.read_text(encoding="utf-8")) if path.exists() else []


def append_event(kind, ref, actor, data):
    with lock():
        log = events()
        e = {"seq": len(log) + 1, "utc": now(), "kind": kind, "ref": ref, "actor": actor, "data": data, "prev": log[-1]["hash"] if log else "0" * 64}
        e["hash"] = hashlib.sha256(canonical(e)).hexdigest()
        with open(root() / "ledger" / "events.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return e


def rel(path):
    return Path(path).resolve().relative_to(root()).as_posix()


def log_file(kind, ref, actor, path, **data):
    """Record a file. From now on it counts, with exactly this content."""
    return append_event(kind, ref, actor, {"artifact": rel(path), "sha256": sha_file(path), **data})


# ---------- questions and attempts ----------

def _cards():
    out = []
    for p in sorted((root() / "questions").glob(f"{ID_PREFIX}-*/question.json")):
        c = read_json(p)
        c["_dir"] = p.parent
        out.append(c)
    return out


def questions():
    log, out = events(), _cards()
    for c in out:
        c["state"] = c.get("status")
        if opened_event(c, log):
            best = max((a["level"] for a in _attempts(c, log) if a["state"] == "accepted"), default=None)
            c["state"] = "open" if best is None else "answered" if best >= 3 else "partly-answered"
    return sorted(out, key=lambda c: c["id"])


def question(qid):
    for c in questions():
        if c["id"] == qid:
            return c
    raise OqError(f"no question {qid}")


def opened_event(card, log):
    return next((e for e in log if e["kind"] == "question.opened" and e["ref"] == card["id"]), None)


def attempts(qid):
    card = next((c for c in _cards() if c["id"] == qid), None)
    if card is None:
        raise OqError(f"no question {qid}")
    return _attempts(card, events())


def _attempts(card, log):
    known = {}
    for e in log:
        if isinstance(e["data"], dict) and e["data"].get("artifact"):
            known[(e["data"]["artifact"], e["data"].get("sha256"))] = e["seq"]
    closed = {e["ref"] for e in log if e["kind"] == "finding.resolved"}
    confirmed = {e["data"].get("decision_sha256") for e in log if e["kind"] == "user.confirmed"}
    declined = {e["data"].get("decision_sha256"): e["data"].get("to") for e in log if e["kind"] == "user.declined"}

    # Upheld challenges permanently revoke their target attempt
    upheld_targets = set()
    chal_targets = {}
    for e in log:
        if e["kind"] == "challenge.opened" and isinstance(e["data"], dict):
            chal_targets[e["ref"]] = e["data"].get("target")
        elif e["kind"] == "challenge.resolved" and isinstance(e["data"], dict):
            ruling = e["data"].get("as") or e["data"].get("ruling") or e["data"].get("outcome")
            if ruling == "upheld":
                tgt = e["data"].get("target") or chal_targets.get(e["ref"])
                if tgt:
                    upheld_targets.add(tgt)

    def logged_seq(p):
        return known.get((rel(p), sha_file(p))) if p.is_file() else None

    out, base = [], Path(card["_dir"])
    for d in sorted((base / "attempts").glob("A[0-9][0-9]")):
        if logged_seq(d / "SHA256SUMS") is None:
            continue
        a, name = read_json(d / "attempt.json"), d.name
        ref = f"{card['id']}/{name}"
        a.update(
            id=name, _dir=d, seal=sha_file(d / "SHA256SUMS"), seal_ok=not seal_problems(d),
            check=None, _check_fail_seqs=[], reviews=[], decision=None, _decision_seq=None,
            grade=None, level=None, upheld_challenge=ref in upheld_targets,
        )
        for p in sorted((base / "checks").glob(name + "-K*.json")):
            seq = logged_seq(p)
            if seq is not None:
                k = read_json(p)
                if k.get("attempt_seal") == a["seal"]:
                    a["check"] = dict(k, id=p.stem, _seq=seq)
                    if k.get("result") == "fail":
                        a["_check_fail_seqs"].append(seq)
        for p in sorted((base / "reviews").glob(name + "-R*")):
            r = read_json(p / "review.json") if logged_seq(p / "SHA256SUMS") is not None and not seal_problems(p) else {}
            if r.get("attempt_seal") == a["seal"]:
                for f in r.get("findings") or []:
                    f["status"] = "closed" if f["id"] in closed else f.get("status", "open")
                a["reviews"].append(dict(r, id=p.name, _dir=p))
        for p in sorted((base / "decisions").glob(name + "-D*.json")):
            seq = logged_seq(p)
            if seq is not None:
                a["decision"] = dict(read_json(p), id=p.stem, _sha256=sha_file(p))
                a["_decision_seq"] = seq
        _state(a, confirmed, declined)
        out.append(a)
    return out


def _state(a, confirmed, declined=None):
    declined = declined or {}
    k, d = a["check"], a["decision"]
    passed = bool(k) and k["result"] == "pass" and a.get("seal_ok", True)
    a["verification"] = "replayed" if passed and k.get("replayed") else "self-reported"
    a["state"] = "checked" if passed else "check-failed" if k and k["result"] == "fail" else "submitted"
    if not d:
        return
    a.update(level=d["level"], grade=d["grade"], verification=d["verification"], state=d["outcome"])
    if d["outcome"] == "waiting-user":
        if d["_sha256"] in confirmed:
            a.update(state="accepted", verification="human-confirmed")
        elif d["_sha256"] in declined and declined[d["_sha256"]] in ("needs-changes", "not-accepted"):
            a.update(state=declined[d["_sha256"]])
    if a["state"] == "accepted":
        dseq = a.get("_decision_seq") or 0
        failed_after = any(s > dseq for s in a.get("_check_fail_seqs") or [])
        if a.get("upheld_challenge") or failed_after or not all(i["ok"] for i in conditions(a)):
            a["state"] = "revoked"


def is_reproduction(card, a):
    """The author says so, or the literature solved the question before."""
    return a.get("claim_type") == "reproduction" or (card.get("origin") or {}).get("literature") == "solved"


def conditions(a, level_hint=None, grade_hint=None):
    """The four conditions of the decision rule, from the current files.

    Dual-tier review rule:
    - If reviews exist, another model family must confirm and every review must agree.
    - If zero reviews exist, L1-L2 non-Grade-A attempts may pass condition 3 on the frozen checker alone.
      L3-L4 and Grade A always require an opposite-family review.
    """
    k, rs = a["check"] or {}, a["reviews"]
    author = a["agent"]["family"]
    yes = [r for r in rs if r["verdict"] in ("confirm", "confirm-with-qualifier") and r["reviewer"]["family"] != author]
    dup = next((i for i in k.get("items", []) if i["name"] == "duplicate"), None)
    bad = [f["id"] for r in rs for f in r.get("findings") or [] if f["severity"] in ("blocker", "high") and f["status"] == "open"]
    seal_ok = a.get("seal_ok", True)
    lv = level_hint if level_hint is not None else (a.get("level") if a.get("level") is not None else ((k.get("verdict") or {}).get("level") or 0))
    gr = grade_hint if grade_hint is not None else a.get("grade")
    if rs:
        rev_ok = bool(yes) and len(yes) == len(rs)
        rev_ev = [f"{r['id']} {r['verdict']}" for r in rs]
    else:
        rev_ok = (1 <= lv <= 2) and (gr != "A")
        rev_ev = ["L1-L2 fast checker acceptance (no review yet)"] if rev_ok else ["needs opposite-family review"]
    return [
        {"name": "The latest check of this sealed hash passed", "ok": bool(seal_ok and k.get("result") == "pass"), "evidence": k.get("id") if seal_ok else "seal mismatch"},
        {"name": "Not a duplicate of an earlier attempt", "ok": bool(dup and dup["ok"]), "evidence": dup and dup["note"]},
        {"name": "Another model family confirms and no review disagrees", "ok": rev_ok, "evidence": rev_ev},
        {"name": "No blocker or high finding is open", "ok": (not bad) and (not a.get("upheld_challenge")), "evidence": (["upheld challenge"] if a.get("upheld_challenge") else bad) or "none open"},
    ]

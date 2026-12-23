"""Generated views: rank, board, ledger tables, and spawn (open ends -> proposed cards).

Nothing here changes a state. Every number is recomputed from core.attempts() and core.events().
"""
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from . import core, life

SPAWN_MAX = 3
USER_KINDS = ("question.opened", "user.confirmed", "user.declined", "challenge.resolved")
REF = re.compile(rf"({re.escape(core.ID_PREFIX)}-(?:\d{{4}}|9\d{{4,5}}))/(A\d+)")


# ---------- small helpers ----------

def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def aid(a):
    return a.get("id") or Path(a["_dir"]).name


def write_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def sections(text):
    """`## Heading` -> body. Headings are matched in lower case."""
    out, name = {}, None
    for line in (text or "").splitlines():
        m = re.match(r"##\s+(.+?)\s*#*\s*$", line)
        if m:
            name = m.group(1).strip().lower()
            out.setdefault(name, [])
        elif name is not None:
            out[name].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def answer_sections(a):
    p = Path(a["_dir"]) / "ANSWER.md"
    return sections(p.read_text(encoding="utf-8", errors="replace")) if p.is_file() else {}


def bullets(text):
    """Bullet items. An indented line continues the item above it."""
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"\s{0,3}(?:[-*+]|\d+[.)])\s+(.*)", line)
        if m:
            out.append(m.group(1).strip())
        elif out and line[:1] in (" ", "\t") and line.strip():
            out[-1] += " " + line.strip()
    return [b for b in out if b]


def norm_title(s):
    s = unicodedata.normalize("NFKC", s or "").casefold()
    return " ".join(re.sub(r"[^\w]+|_", " ", s).split())


def mdx(s):
    """One line of untrusted text for a Markdown list or table."""
    s = " ".join(str("" if s is None else s).split())
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([|`\[\]*\\])", r"\\\1", s)


# ---------- ranking ----------

def status_index(s):
    return core.STATUS_ORDER.index(s) if s in core.STATUS_ORDER else -1


def score_of(a):
    """The checker's score: from the decision, else from the latest check."""
    d, k = a.get("decision") or {}, a.get("check") or {}
    for box in (d, k.get("verdict"), k.get("checker_verdict"), k.get("checker"), k):
        if isinstance(box, dict) and isinstance(box.get("score"), (int, float)) and not isinstance(box.get("score"), bool):
            return box["score"]
    return None


def cost_of(a):
    c = a.get("cost") or {}
    return c.get("tokens"), c.get("wall_minutes")


def order_key(a, direction):
    """Level, status, metric, cost. An unknown metric or cost comes last."""
    def last(x, sign=1):
        return (1, 0) if x is None else (0, sign * x)
    tok, wall = cost_of(a)
    return (-(a.get("level") or 0), -status_index(a.get("verification")),
            last(score_of(a), -1 if direction == "max" else 1), last(tok), last(wall))


def accepted_at(events):
    """OT-900001/Ann -> seq of the last event that accepted it."""
    out = {}
    for e in events:
        m = REF.match(str(e.get("ref", "")))
        if m and (e["kind"] == "user.confirmed" or (e["kind"] == "decision.made" and (e.get("data") or {}).get("outcome") == "accepted")):
            out[m.group(0)] = e["seq"]
    return out


def rank_question(card, atts, events):
    """Rows for the accepted attempts, best first: {id, rank, reference, credit, stored, differs, seq}.

    Credit is the gain in points over the reference answer at the time of the decision, in event order.
    """
    direction = (card.get("metric") or {}).get("direction")
    seqs = accepted_at(events)
    live = [a for a in atts if a.get("state") == "accepted"]
    seq = {aid(a): seqs.get("%s/%s" % (card["id"], aid(a))) for a in live}
    live.sort(key=lambda a: (seq[aid(a)] is None, seq[aid(a)] or 0, aid(a)))
    rows, best = {}, 0
    for a in live:
        pts = core.POINTS[a.get("level") or 0]
        credit = 0 if core.is_reproduction(card, a) else max(0, pts - best)
        best = max(best, pts)
        stored = (a.get("decision") or {}).get("points_gained")
        rows[aid(a)] = {"id": aid(a), "credit": credit, "stored": stored, "seq": seq[aid(a)],
                        "differs": stored is not None and stored != credit}
    out = []
    for i, a in enumerate(sorted(live, key=lambda a: order_key(a, direction) + (seq[aid(a)] or 0,))):
        out.append(dict(rows[aid(a)], rank=i + 1, reference=i == 0))
    return out


class Snapshot:
    """One consistent read of the repo, shared by every view."""

    def __init__(self):
        self.events = core.events()
        self.cards = core.questions()
        self.atts = {c["id"]: core.attempts(c["id"]) if (Path(c["_dir"]) / "attempts").is_dir() else [] for c in self.cards}
        self.rank = {c["id"]: rank_question(c, self.atts[c["id"]], self.events) for c in self.cards}

    def rows(self):
        for c in self.cards:
            by = {r["id"]: r for r in self.rank[c["id"]]}
            for a in self.atts[c["id"]]:
                yield c, a, by.get(aid(a))

    def agents(self):
        """(model, family) -> points, accepted, revoked. Best first."""
        t = {}
        for _, a, r in self.rows():
            g = a.get("agent") or {}
            k = (g.get("model") or g.get("name") or "?", g.get("family") or "?")
            d = t.setdefault(k, {"model": k[0], "family": k[1], "points": 0, "accepted": 0, "revoked": 0})
            d["points"] += r["credit"] if r else 0
            d["accepted"] += bool(r)
            d["revoked"] += a.get("state") == "revoked"
        return sorted((d for d in t.values() if d["accepted"] or d["revoked"]), key=lambda d: (-d["points"], d["model"]))


# ---------- what is missing before a card can open ----------

def filled(x):
    return x not in (None, "", [], {})


def checker_info(card):
    """Counts only. A private case is never opened here except for its expected verdict."""
    d = Path(card["_dir"]) / "checker"
    if not d.is_dir():
        return None
    info = {"has_check": (d / "check.py").is_file(), "has_format": (d / "ANSWER_FORMAT.md").is_file(), "cases": 0, "private": 0, "good": 0, "refusals": 0}
    for name, key in (("cases", "cases"), ("cases_private", "private")):
        for e in sorted((d / name).glob("*/expect.json")):
            info[key] += 1
            try:
                x = json.loads(e.read_text(encoding="utf-8"))
            except ValueError:
                continue
            good = x.get("valid") is True and (x.get("level") or 0) > 0
            info["good" if good else "refusals"] += 1
    return info


def gates(card):
    """The items that `oq open` needs. The names are for the reader; core validation is the authority."""
    A, m, ms, b, p = (card.get(k) or {} for k in ("acceptance", "metric", "milestones", "budget", "poser"))
    c = checker_info(card)
    out = [
        ("Statement", filled(card.get("statement")), ""),
        ("Kind of answer", filled(card.get("answer_type")), ""),
        ("Acceptance rule", filled(A.get("rule")), ""),
        ("Threshold for a gain", A.get("improvement_threshold") is not None, ""),
        ("Falsifier", filled(card.get("falsifier")), ""),
        ("Trivial answer that must fail", filled(card.get("vacuity_check")), ""),
        ("Metric for ranking", all(filled(m.get(k)) for k in ("text", "name", "direction")), "partly written" if m else ""),
        ("Milestones L1 to L4", all(filled(ms.get(k)) for k in ("L1", "L2", "L3", "L4")), ""),
        ("Budget", filled(b.get("class")) and b.get("wall_minutes") is not None, ""),
        ("Poser", filled(p.get("agent")) and filled(p.get("family")), ""),
        ("Checker with refusal tests", bool(c and c["has_check"] and c["has_format"] and c["good"] >= 1 and c["refusals"] >= 4),
         "%d good and %d refusal cases" % (c["good"], c["refusals"]) if c else ""),
    ]
    rows = [{"name": n, "ok": bool(ok), "note": note} for n, ok, note in out]
    if all(r["ok"] for r in rows):
        problems = life.card_problems(card)
        if problems:
            rows.append({"name": "Card validation", "ok": False, "note": "; ".join(problems[:3])})
    rows.append({"name": "Your approval", "ok": opened(card), "note": "waiting"})
    return rows


def opened(card):
    return (Path(card["_dir"]) / "FROZEN.json").is_file()


def state_of(card):
    return card.get("state") or card.get("status")


def ready(card):
    return state_of(card) == "proposed" and all(g["ok"] for g in gates(card) if g["name"] != "Your approval")


# ---------- the board ----------

def challenges(card, events):
    """Challenge files with their derived status."""
    ruled = {}
    for e in events:
        if e["kind"] == "challenge.resolved":
            d = e.get("data") or {}
            ruled[str(e.get("ref", ""))] = d.get("as") or d.get("status") or d.get("ruling") or d.get("outcome") or "resolved"
    out = []
    for f in sorted((Path(card["_dir"]) / "challenges").glob("C*.json")):
        c = json.loads(f.read_text(encoding="utf-8"))
        ref = "%s/%s" % (card["id"], f.stem)
        out.append(dict(c, id=f.stem, ref=ref, status=ruled.get(ref) or c.get("status") or "open"))
    return out


def needs_you(snap):
    """[{kind, title, text, refs, say}]. `say` is a line the user can copy to an agent."""
    out = []
    ok = [c["id"] for c in snap.cards if ready(c)]
    if ok:
        out.append({"kind": "open", "title": "Approve %d %s" % (len(ok), "question" if len(ok) == 1 else "questions"),
                    "text": "The card and the checker are complete. Read them, then approve or change them.", "refs": ok,
                    "say": "I approve these %s questions as they are now. Open them: %%s." % core.REPO_NAME % ", ".join(ok)})
    for c, a, _ in snap.rows():
        if a.get("state") != "waiting-user":
            continue
        ref, d = "%s/%s" % (c["id"], aid(a)), a.get("decision") or {}
        dispute = is_dispute(a)
        out.append({"kind": "dispute" if dispute else "grade-a", "refs": [ref],
                    "title": ("Rule on a dispute" if dispute else "Confirm a result") + ": " + c["title"],
                    "text": ("The reviews do not settle it%s." % (" after the second round" if (d.get("round") or 1) > 1 else "") if dispute else
                             "The four conditions hold. L%s, grade %s. It counts only after you confirm." % (a.get("level"), a.get("grade") or "not set")),
                    "say": None if dispute else "I confirm the decision on %s." % ref})
    for c in snap.cards:
        for ch in challenges(c, snap.events):
            if ch["status"] == "open":
                out.append({"kind": "challenge", "title": "Rule on a challenge: " + c["title"], "refs": [ch["ref"]],
                            "text": "Challenge %s against %s is open. Uphold it or dismiss it." % (ch["id"], ch.get("target") or c["id"]), "say": None})
    hold = [c["id"] for c in snap.cards if state_of(c) == "hold-hardware"]
    if hold:
        out.append({"kind": "hardware", "title": "Device questions stay on hold", "refs": hold, "say": None,
                    "text": "%d %s. Nothing runs without your named approval and a token cap." % (len(hold), "question needs hardware" if len(hold) == 1 else "questions need hardware")})
    return out


def is_dispute(a):
    """waiting-user without the four conditions is a dispute; with them it is a confirmation."""
    items = rule_items(a.get("decision") or {})
    return not items or not all(i["ok"] for i in items)


def rule_items(d):
    """The four conditions as [{name, ok}], from a list or a mapping."""
    raw = d.get("rule_items") or []
    if isinstance(raw, dict):
        raw = [dict(v if isinstance(v, dict) else {"ok": v}, name=k) for k, v in raw.items()]
    out = []
    for i in raw:
        ok = next((i[k] for k in ("ok", "pass", "holds", "value", "result", "met") if k in i), False)
        out.append({"name": str(next((i[k] for k in ("name", "item", "text", "condition", "rule", "id") if i.get(k)), "?")).replace("_", " "), "ok": ok is True or ok == "pass"})
    return out


def approaches(snap):
    return [{"ref": "%s/%s" % (c["id"], aid(a)), "text": a["new_approach"] if isinstance(a["new_approach"], str) else json.dumps(a["new_approach"], ensure_ascii=False)}
            for c, a, _ in snap.rows() if a.get("new_approach")]


def user_actions(snap):
    """Every event that says it was the user. The user checks them."""
    out = []
    for e in snap.events:
        actor, d = e.get("actor"), e.get("data") or {}
        name = actor.get("name") or actor.get("family") if isinstance(actor, dict) else actor
        if e["kind"] in USER_KINDS or str(name).lower() in ("user", "human"):
            out.append({"utc": e["utc"], "kind": e["kind"], "ref": e["ref"], "actor": str(name),
                        "text": next((d[k] for k in ("approval", "approval_text", "reason", "evidence") if isinstance(d.get(k), str)), "")})
    return out[::-1]


def review_debt(snap):
    return [{"ref": "%s/%s" % (c["id"], aid(a)), "text": "checked, waits for a review by another family than %s" % ((a.get("agent") or {}).get("family") or "?")}
            for c, a, _ in snap.rows() if a.get("state") == "checked" and not a.get("reviews")]


def recent(snap, k=20):
    out = []
    for e in snap.events[::-1][:k]:
        actor = e.get("actor")
        out.append({"utc": e["utc"], "kind": e["kind"], "ref": e["ref"], "actor": str(actor.get("name") if isinstance(actor, dict) else actor)})
    return out


def legacy_results():
    p = core.root() / "legacy" / "results.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.is_file() else []


def domains():
    for p in (
        core.root() / "config" / "domains.json",
        core.root() / "legacy" / "domains.json",
        Path(__file__).resolve().parents[2] / "config" / "domains.json",
    ):
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    return {}


STATES = ["proposed", "open", "partly-answered", "answered", "hold-hardware", "retired"]


def board_md(snap):
    L = ["# Board", "", "Generated by `oq board`. Do not edit.", "", "## Needs you", ""]
    need = needs_you(snap)
    for x in need:
        L.append("- **%s** — %s" % (mdx(x["title"]), mdx(x["text"])))
        L.append("  %s" % ", ".join(x["refs"]))
    if not need:
        L.append("Nothing needs you now.")
    new = approaches(snap)
    if new:
        L += ["", "## New approaches", "", "These solvers started again instead of revising. They gave this reason.", ""]
        L += ["- %s — %s" % (x["ref"], mdx(x["text"])) for x in new]
    L += ["", "## Your recorded actions", "", "Check that each one was really yours. The tool cannot prove it.", ""]
    acts = user_actions(snap)
    L += ["- %s %s %s%s" % (x["utc"], x["kind"], mdx(x["ref"]), " — “%s”" % mdx(x["text"]) if x["text"] else "") for x in acts] or ["No action of yours is recorded yet."]
    names = domains()
    L += ["", "## Questions by field", "", "| Field | %s |" % " | ".join(STATES), "|---|%s" % ("---:|" * len(STATES))]
    for d in list(names) + sorted({c.get("domain") for c in snap.cards} - set(names) - {None}):
        cs = [state_of(c) for c in snap.cards if c.get("domain") == d]
        L.append("| %s | %s |" % (mdx(names.get(d, d)), " | ".join(str(cs.count(s)) for s in STATES)))
    L += ["", "## Accepted answers", ""]
    acc = [(c, a, r) for c, a, r in snap.rows() if r]
    if acc:
        L += ["| Rank | Attempt | Question | Level | Status | Grade | Credit |", "|---:|---|---|---|---|---|---:|"]
        L += ["| %d | %s/%s | %s | L%s | %s | %s | %d |" % (r["rank"], c["id"], aid(a), mdx(c["title"]), a.get("level"), mdx(a.get("verification")), mdx(a.get("grade")), r["credit"]) for c, a, r in acc]
    else:
        L.append("No answer is accepted yet.")
    diff = [(c, a, r) for c, a, r in acc if r["differs"]]
    if diff:
        L += ["", "Credit that differs from the stored decision:", ""]
        L += ["- %s/%s: stored %s, recomputed %s" % (c["id"], aid(a), r["stored"], r["credit"]) for c, a, r in diff]
    debt, pend = review_debt(snap), [r for r in legacy_results() if r.get("audit") == "pending"]
    L += ["", "## Reviews still owed", ""]
    L += ["- %s: %s" % (x["ref"], mdx(x["text"])) for x in debt] or [f"No {core.REPO_NAME} attempt waits for a review."]
    if pend:
        L += ["", "%d existing results wait for an audit by another model family: %s." % (len(pend), ", ".join(mdx(r["id"]) for r in pend))]
    L += ["", "## Recent events", ""]
    L += ["- %s %s %s by %s" % (x["utc"], x["kind"], mdx(x["ref"]), mdx(x["actor"])) for x in recent(snap)] or ["The event log is empty."]
    return "\n".join(L) + "\n"


# ---------- ledger tables ----------

def ledger_files(snap):
    q, a_, r_ = [], [], []
    for c in snap.cards:
        rk = snap.rank[c["id"]]
        q.append({"id": c["id"], "title": c["title"], "domain": c.get("domain"), "profile": c.get("profile"), "state": state_of(c),
                  "priority": c.get("priority"), "attempts": len(snap.atts[c["id"]]), "accepted": len(rk),
                  "reference": rk[0]["id"] if rk else None, "points": sum(r["credit"] for r in rk)})
    for c, a, r in snap.rows():
        g = a.get("agent") or {}
        a_.append({"question": c["id"], "attempt": aid(a), "state": a.get("state"), "level": a.get("level"), "verification": a.get("verification"),
                   "grade": a.get("grade"), "claim_type": a.get("claim_type"), "model": g.get("model"), "family": g.get("family"),
                   "score": score_of(a), "cost": a.get("cost"), "rank": r and r["rank"], "credit": r["credit"] if r else 0,
                   "seal": a.get("seal"), "created": a.get("created")})
        for v in a.get("reviews") or []:
            w = v.get("reviewer") or {}
            r_.append({"question": c["id"], "attempt": aid(a), "review": review_id(v), "model": w.get("model"), "family": w.get("family"),
                       "verdict": v.get("verdict"), "level_confirmed": v.get("level_confirmed"),
                       "findings": [{"id": f.get("id"), "severity": f.get("severity"), "status": f.get("status")} for f in v.get("findings") or []],
                       "created": v.get("created")})
    dump = lambda rows: "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows)
    return {"questions.jsonl": dump(q), "attempts.jsonl": dump(a_), "reviews.jsonl": dump(r_)}


def review_id(v):
    return v.get("id") or (Path(v["_dir"]).name if v.get("_dir") else "?")


# ---------- spawn ----------

def slug(t):
    t = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", t).lower()).strip("-")
    out = ""
    for w in t.split("-"):
        if out and len(out) + len(w) > 44:
            break
        out += ("-" if out else "") + w[:44]
    return out or "question"


def open_end_title(b):
    t = re.sub(r"\[[A-Z-]+\]\s*", "", re.sub(r"[`*]", "", b)).strip()
    t = re.split(r"(?<=[.?!])\s", t)[0].rstrip(".")
    return t if len(t) <= 95 else t[:95].rsplit(" ", 1)[0]


def spawn(qid, att, actor="curator"):
    """At most 3 proposed cards per result, over all calls. Returns (new cards, refusals)."""
    card = core.question(qid)
    a = next((x for x in core.attempts(qid) if aid(x) == att), None)
    if a is None:
        raise core.OqError("%s has no attempt %s" % (qid, att))
    if a.get("state") != "accepted":
        raise core.OqError("%s/%s is %s. Only an accepted result gives new questions." % (qid, att, a.get("state")))
    ref, cards = "%s/%s" % (qid, att), core.questions()
    items = [b for b in bullets(answer_sections(a).get("open ends")) if norm_title(b) not in ("", "none", "n a", "nothing", "no open ends")]
    left = SPAWN_MAX - sum((c.get("origin") or {}).get("attempt") == ref for c in cards)
    titles, made, refused = {norm_title(c["title"]): c["id"] for c in cards}, [], []
    top = max([int(c["id"].split("-", 1)[1]) for c in cards if int(c["id"].split("-", 1)[1]) >= 900001] or [900000])
    for b in items:
        title = open_end_title(b)
        key = norm_title(title)
        if key in titles:
            refused.append((title, "same title as %s" % titles[key]))
            continue
        if left <= 0:
            refused.append((title, "a result gives at most %d questions" % SPAWN_MAX))
            continue
        top, left = top + 1, left - 1
        new = {"id": "%s-%06d" % (core.ID_PREFIX, top), "slug": slug(title), "title": title, "domain": card.get("domain"), "profile": card.get("profile"),
               "status": "hold-hardware" if card.get("profile") == "device-run" else "proposed", "priority": 3,
               "origin": {"legacy_id": None, "collection": f"{core.REPO_NAME} open end", "source": None, "literature": None, "question": qid, "attempt": ref},
               "poser": None, "statement": b, "next_step": None, "open_part": None, "known": [], "answer_type": None,
               "acceptance": {"checker": None, "rule": None, "upper_certificate": None, "lower_certificate": None, "improvement_threshold": None,
                              "python": (card.get("acceptance") or {}).get("python") or "system", "check_minutes": 10},
               "falsifier": None, "metric": None, "milestones": None, "budget": None, "hardware": card.get("hardware") or "none", "vacuity_check": None,
               "notes_for_solver": None, "related": [qid], "legacy_results": [], "refs": []}
        path = core.root() / "questions" / ("%s-%s" % (new["id"], new["slug"])) / "question.json"
        if path.parent.exists():
            raise core.OqError("%s exists already" % path.parent.name)
        write_atomic(path, json.dumps(new, ensure_ascii=False, indent=2) + "\n")
        core.append_event("question.proposed", new["id"], actor, {"from": ref, "title": title})
        titles[key] = new["id"]
        made.append(new)
    return made, refused


# ---------- commands ----------

def cmd_rank(args):
    snap = Snapshot()
    if args.question:
        core.question(args.question)
    rows = [(c, a, r) for c, a, r in snap.rows() if r and args.question in (None, c["id"])]
    if args.json:
        print(json.dumps([dict(r, question=c["id"], level=a.get("level"), verification=a.get("verification"), score=score_of(a)) for c, a, r in rows], indent=2))
        return 0
    if not rows:
        print("No answer is accepted yet.")
        return 0
    for c, a, r in sorted(rows, key=lambda x: (x[0]["id"], x[2]["rank"])):
        print("%s  %d. %s  L%s  %-15s  score %s  +%d points%s" % (c["id"], r["rank"], aid(a), a.get("level"), a.get("verification"), score_of(a), r["credit"], "  reference answer" if r["reference"] else ""))
        if r["differs"]:
            print("    differs: the decision stores %s points, the event log gives %d" % (r["stored"], r["credit"]))
        if r["seq"] is None:
            print("    warning: no event accepts this attempt")
    if not args.question:
        print("\nSolvers")
        for g in snap.agents():
            print("  %-24s %4d points  %d accepted  %d revoked" % ("%s (%s)" % (g["model"], g["family"]), g["points"], g["accepted"], g["revoked"]))
    return 0


def cmd_board(args):
    snap = Snapshot()
    write_atomic(core.root() / "board" / "BOARD.md", board_md(snap))
    print("board/BOARD.md: %d things need you" % len(needs_you(snap)))
    return 0


def cmd_ledger(args):
    files, base = ledger_files(Snapshot()), core.root() / "ledger"
    if args.check:
        stale = [n for n, t in files.items() if not (base / n).is_file() or (base / n).read_text(encoding="utf-8") != t]
        if stale:
            raise core.OqError("stale: %s. Run `oq ledger`." % ", ".join("ledger/" + n for n in stale))
        print("ledger tables are current")
        return 0
    for n, t in files.items():
        write_atomic(base / n, t)
        print("ledger/%s: %d rows" % (n, t.count("\n")))
    return 0


def cmd_spawn(args):
    with core.lock():                   # the new ids are given out under the ledger lock
        made, refused = spawn(args.question, args.attempt, args.agent)
    for c in made:
        print("%s proposed: %s" % (c["id"], c["title"]))
    for t, why in refused:
        print("refused: %s (%s)" % (t, why))
    if not made:
        raise core.OqError("no new question from %s/%s" % (args.question, args.attempt))
    return 0


def register(sub):
    p = sub.add_parser("rank", help="order the accepted answers and recompute the points")
    p.add_argument("question", nargs="?")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_rank)
    p = sub.add_parser("board", help="write board/BOARD.md")
    p.set_defaults(func=cmd_board)
    p = sub.add_parser("ledger", help="write the generated tables in ledger/")
    p.add_argument("--check", action="store_true", help="fail when a table is stale")
    p.set_defaults(func=cmd_ledger)
    p = sub.add_parser("spawn", help="turn the open ends of an accepted answer into proposed questions")
    p.add_argument("question")
    p.add_argument("attempt")
    p.add_argument("--agent", default="curator", help="who runs this, for the event log")
    p.set_defaults(func=cmd_spawn)

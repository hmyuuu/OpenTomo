"""Build the static site from the live repo: site_src/ + data -> site/.

Card, attempt and review text is untrusted. data.json holds it as plain text, and app.js escapes every value.
Withheld: when a question has a benchmark task, no text of its attempts, reviews or decisions is published.
Exception: the card says `literature: solved`. That answer is public, and the task is marked open book.
Never published: checker/cases_private/, bench/keys/, check.py, answer.json, session ids, home paths.
publish_guard() reads the finished files and stops the build when one of these got in.
"""
import json
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path

from . import bench, core, life, views

BASE_URL = "http://127.0.0.1:8787"
SRC = Path(__file__).resolve().parents[2] / "site_src"
PROFILES = [
    ("witness", "An exact checker accepts any candidate. A converse certificate excludes smaller ones."),
    ("proof", "The Lean statement is fixed in the card. The build has 0 sorry and only whitelisted axioms."),
    ("simulation", "Frozen model, seeds and endpoint. A gain counts only above k times the combined uncertainty."),
    ("sdp-bound", "Primal/dual semidefinite-program or convex certificate verified independently."),
    ("mechanism", "A quantitative scaling law or structural prediction tested on held-out instances."),
    ("benchmark", "Reproducible baseline comparison with frozen instances and deterministic scoring."),
]
HOME = re.compile(r"(?:/Users|/home)/[A-Za-z0-9._-]+")
PRIVATE_TEXT = [
    ("a home path", HOME),
    ("a private key or a token", life.SECRET),
    ("a private e-mail address", re.compile(r"[\w.+-]+@(?:gmail|outlook|hotmail|icloud|qq|163)\.")),
]


def scrub(x):
    """Replace home folders by ~ in every string."""
    if isinstance(x, str):
        return HOME.sub("~", x)
    if isinstance(x, list):
        return [scrub(v) for v in x]
    if isinstance(x, dict):
        return {k: scrub(v) for k, v in x.items()}
    return x


def pick(d, *keys):
    d = d if isinstance(d, dict) else {}
    return {k: d.get(k) for k in keys}


def is_withheld(card, tasks):
    """A withdrawn task still withholds: its text may be frozen again.

    An answer that the card calls solved in the literature is public already, so hiding it protects nothing.
    """
    public = (card.get("origin") or {}).get("literature") == "solved"
    return not public and any(t["question"] == card["id"] for t in tasks)


# ---------- one attempt ----------

def check_view(k, hide):
    """`ok` is true, false, or null for a tool fault. A note can quote the answer, so it is withheld with the rest."""
    return k and {"id": k.get("id") or "", "result": k.get("result"),
                  "items": [{"name": str(i.get("name")).replace("_", " "), "ok": i.get("ok"), "note": None if hide else str(i.get("note") or "")} for i in k.get("items") or []]}


def review_view(v, hide):
    rec = v.get("recomputed") or []
    return {"id": views.review_id(v), "reviewer": pick(v.get("reviewer"), "name", "model", "family"), "verdict": v.get("verdict"),
            "level_confirmed": v.get("level_confirmed"), "created": v.get("created"), "recomputed_count": len(rec),
            "recomputed": None if hide else [pick(r, "claim", "decisive", "author_value", "reviewer_value", "agrees") for r in rec],
            "findings": [dict(pick(f, "id", "severity", "status"), text=None if hide else f.get("text")) for f in v.get("findings") or []],
            "doubts": None if hide else v.get("doubts")}


def attempt_view(card, a, row, chal, hide):
    d, aid, qid = a.get("decision"), views.aid(a), card["id"]
    s = {} if hide else views.answer_sections(a)
    return {
        "id": aid, "question": qid, "state": a.get("state"), "level": a.get("level"), "verification": a.get("verification"), "grade": a.get("grade"),
        "claim_type": a.get("claim_type"), "agent": pick(a.get("agent"), "name", "model", "family"), "cost": pick(a.get("cost"), "tokens", "wall_minutes"),
        "score": views.score_of(a), "created": a.get("created"), "seal": str(a.get("seal") or "")[:12], "revises": a.get("revises"),
        "new_approach": None if hide else a.get("new_approach"), "rank": row and row["rank"], "reference": bool(row and row["reference"]),
        "credit": row["credit"] if row else 0, "withheld": hide, "path": "questions/%s/attempts/%s/" % (Path(card["_dir"]).name, aid),
        "text": None if hide else {"result": s.get("result"), "not_claimed": s.get("what is not claimed"), "open_ends": s.get("open ends")},
        "check": check_view(a.get("check"), hide), "reviews": [review_view(v, hide) for v in a.get("reviews") or []],
        "decision": d and {"id": d.get("id") or "", "outcome": d.get("outcome"), "reason": None if hide else d.get("reason"), "created": d.get("created"),
                           "rule_items": views.rule_items(d), "qualifiers": [] if hide else [q if isinstance(q, str) else json.dumps(q, ensure_ascii=False) for q in d.get("qualifiers") or []]},
        "challenges": [dict(pick(c, "id", "status"), text=None if hide else c.get("text")) for c in chal if aid in str(c.get("target", ""))],
    }


# ---------- one question ----------

def question_view(snap, card, tasks):
    qid, hide = card["id"], is_withheld(card, tasks)
    rows, chal = {r["id"]: r for r in snap.rank[qid]}, views.challenges(card, snap.events)
    atts = [attempt_view(card, a, rows.get(views.aid(a)), chal, hide) for a in snap.atts[qid]]
    atts.sort(key=lambda a: (a["rank"] is None, a["rank"] or 0, a["id"]))
    d, o, info = Path(card["_dir"]), card.get("origin") or {}, views.checker_info(card)
    checker = None
    if info:
        fmt = d / "checker" / "ANSWER_FORMAT.md"
        checker = {"has_check": info["has_check"], "cases": info["cases"], "private": info["private"], "format": fmt.read_text(encoding="utf-8", errors="replace") if fmt.is_file() else None}
    frozen = None
    if views.opened(card):
        frozen = {"time": next((e["utc"] for e in snap.events if e["kind"] == "question.opened" and e["ref"] == qid), None)}
    return {
        "id": qid, "key": o.get("legacy_id") or "", "title": card["title"], "field": card.get("domain"), "profile": card.get("profile"), "state": views.state_of(card),
        "priority": card.get("priority") or 9, "literature": o.get("literature"), "origin": pick(o, "collection", "source", "attempt"),
        "poser": card.get("poser") and pick(card["poser"], "agent", "family"), "statement": card.get("statement") or "", "next_step": card.get("next_step"), "open_part": card.get("open_part"),
        "known": [pick(k, "instance", "lower", "upper", "status", "source") if isinstance(k, dict) else {"instance": str(k), "lower": None, "upper": None, "status": None, "source": None} for k in card.get("known") or []], "answer_type": card.get("answer_type"),
        "acceptance": pick(card.get("acceptance"), "rule", "upper_certificate", "lower_certificate", "improvement_threshold", "python", "check_minutes"),
        "falsifier": card.get("falsifier"), "metric": card.get("metric"), "milestones": card.get("milestones"), "budget": card.get("budget"), "hardware": card.get("hardware"),
        "vacuity_check": card.get("vacuity_check"), "notes": card.get("notes_for_solver"), "related": card.get("related") or [], "legacy": card.get("legacy_results") or [],
        "refs": [pick(r, "text", "url") if isinstance(r, dict) else {"text": str(r), "url": None} for r in card.get("refs") or []], "gates": views.gates(card), "checker": checker, "frozen": frozen,
        "withheld": hide, "tasks": [t["id"] for t in tasks if t["question"] == qid], "attempts": atts,
    }


def agent_card(q, base_url):
    """q/OT-900001.json: what an agent reads. Attempts are listed without any text, because a solver must not read them."""
    keep = ("id", "title", "field", "profile", "state", "statement", "next_step", "open_part", "known", "answer_type", "acceptance", "falsifier", "metric", "milestones",
            "budget", "hardware", "vacuity_check", "notes", "related", "refs", "origin")
    out = {k: q[k] for k in keep}
    out["open_for_attempts"] = q["state"] in ("open", "partly-answered", "answered")
    out["missing_before_open"] = [g["name"] for g in q["gates"] if not g["ok"]]
    out["answer_format"] = q["checker"] and q["checker"]["format"]
    out["attempts"] = [pick(a, "id", "state", "level", "verification", "score", "rank") for a in q["attempts"]]
    out["legacy_results"] = q["legacy"]
    out["instructions"] = base_url + "/join.txt"
    return out


# ---------- all files ----------

def collect(snap, base_url, log=20):
    """(data, files) of one root. `files` maps a site path to its text."""
    tasks = bench.tasks()
    for t in tasks:
        t["withdrawn"] = bool(t.get("withdrawn")) or not bench.source_stands(t)
    qs = [question_view(snap, c, tasks) for c in snap.cards]
    hidden = {q["id"] for q in qs if q["withheld"]}

    def hide_text(rows):
        """Free text about a withheld question is dropped."""
        return [dict(r, text=None if str(r["ref"]).split("/")[0] in hidden else r["text"]) for r in rows]
    names = views.domains()
    fields = [{"key": k, "name": n} for k, n in names.items()] + [{"key": k, "name": k} for k in sorted({q["field"] for q in qs if q["field"]} - set(names))]
    seen = [k for k, _ in PROFILES]
    accepted = sorted((a for q in qs for a in q["attempts"] if a["rank"]), key=lambda a: (-a["level"], a["question"], a["rank"]))
    agents = snap.agents()
    data = {
        "built": views.now(), "fields": fields,
        "profiles": [{"key": k, "check": c} for k, c in PROFILES] + [{"key": k, "check": ""} for k in sorted({q["profile"] for q in qs if q["profile"]} - set(seen))],
        "questions": qs,
        "accepted": [pick(a, "id", "question", "level", "verification", "grade", "credit", "reference", "withheld", "agent") for a in accepted],
        "results": [dict(pick(r, "id", "claim", "tag", "outcome", "audit", "check", "where"), questions=r.get("questions") or [],
                         repos=sorted({x["repo"] for x in r.get("refs") or [] if x.get("repo")})) for r in views.legacy_results()],
        "needs": views.needs_you(snap), "approaches": hide_text(views.approaches(snap)), "actions": hide_text(views.user_actions(snap)),
        "debt": views.review_debt(snap), "events": views.recent(snap, log), "demo": False,
        "progress": {"points": sum(a["points"] for a in agents), "accepted": len(accepted), "revoked": sum(a["revoked"] for a in agents), "agents": agents},
        "bench": {"tasks": [pick(t, "id", "kind", "question", "frozen", "baseline", "open_book", "withdrawn") for t in tasks], "leaderboard": bench.leaderboard()},
    }
    data = scrub(data)
    files = {"data.json": json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"}
    for q in data["questions"]:
        files["q/%s.json" % q["id"]] = json.dumps(agent_card(q, base_url), ensure_ascii=False, indent=1) + "\n"
    for name in ("index.html", "app.css", "app.js", "theme.js"):
        files[name] = (SRC / name).read_text(encoding="utf-8")
    files["join.txt"] = (SRC / "join.txt").read_text(encoding="utf-8").replace("{{BASE}}", base_url)
    return data, files


def publish_guard(snap, files):
    """The last look before the swap. It reads the finished files, so it does not trust the code above."""
    for name, text in files.items():
        for label, rx in PRIVATE_TEXT:
            if rx.search(text):
                raise core.OqError("the site would publish %s in %s" % (label, name))
        for v in ("_dir", "session"):
            if '"%s"' % v in text and name.endswith(".json"):
                raise core.OqError("the site would publish the field %s in %s" % (v, name))
    tasks, flat = bench.tasks(), {}
    for name, text in files.items():
        if name.endswith((".json", ".txt")):
            flat[name] = "\n".join([bench.squeeze(text)] + ([bench.squeeze(s) for s in strings(json.loads(text))] if name.endswith(".json") else []))
    for c in snap.cards:
        hide = is_withheld(c, tasks)
        for label, piece in bench.secret_pieces(c, snap.atts[c["id"]] if hide else (), strict=False):
            for name, text in flat.items():
                if piece in text:
                    raise core.OqError("the site would publish %s in %s" % (label, name))


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, (dict, list)):
        for v in x.values() if isinstance(x, dict) else x:
            yield from strings(v)


def swap(files, out):
    """Write a complete new folder, then rename. A served site is the old one or the new one, never a mix."""
    tmp = bench.scratch("site-")
    new, old = tmp / "new", tmp / "old"
    try:
        for name, text in files.items():
            p = new / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        if out.exists():
            os.rename(out, old)
        try:
            os.rename(new, out)
        except OSError:
            if old.exists():
                os.rename(old, out)
            raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@contextmanager
def other_root(path):
    """Run core on another repo folder for a moment."""
    old = os.environ.get("OQ_ROOT")
    os.environ["OQ_ROOT"] = str(path)
    try:
        yield
    finally:
        os.environ.pop("OQ_ROOT", None) if old is None else os.environ.__setitem__("OQ_ROOT", old)


def demo_files(path, base_url):
    """demo.json: the same data for a demonstration root. It is a separate file, so it never mixes with the real data."""
    path = Path(path).resolve()
    if not (path / "questions").is_dir() or path == core.root().resolve():
        raise core.OqError("--demo needs another folder with questions/ in it")
    with other_root(path):
        snap = views.Snapshot()
        data, _ = collect(snap, base_url, log=500)
        data["note"] = "Demonstration only. Nothing here is in the real ledger."
        files = {"demo.json": json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"}
        publish_guard(snap, files)
    return files


def build(base_url=BASE_URL, demo=None):
    base_url = base_url.rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.:\[\]-]+(?:/[A-Za-z0-9._~/-]*)?", base_url):
        raise core.OqError("--base-url is not a plain http(s) address")
    snap = views.Snapshot()
    data, files = collect(snap, base_url)
    if demo:
        data["demo"] = True
        files["data.json"] = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        files.update(demo_files(demo, base_url))
    publish_guard(snap, files)
    swap(files, core.root() / "site")
    return data, files


def cmd_build(args):
    data, files = build(args.base_url, args.demo)
    print("site/: %d files, %d questions, %d accepted answers, %d existing results, %d things need the user" % (
        len(files), len(data["questions"]), len(data["accepted"]), len(data["results"]), len(data["needs"])))
    return 0


def register(sub):
    s = sub.add_parser("site", help="the static site").add_subparsers(dest="site_command", required=True)
    p = s.add_parser("build", help="build site/ from the repo")
    p.add_argument("--base-url", default=BASE_URL, help="address in join.txt (default: %(default)s)")
    p.add_argument("--demo", metavar="DIR", help="also show this repo folder on a tab named Demo run")
    p.set_defaults(func=cmd_build)

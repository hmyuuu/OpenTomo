"""A small repo in a temp folder for the views, bench and site tests. It never touches the real questions/ or ledger/.

The files follow tools/CONTRACT.md. FakeCore gives the documented core API with states that the test sets, so these tests
check views, bench and site alone. Everything else comes from the real core.

  OT-0001  open, frozen, with a real checker (answer {"n": .., "word": ..}); attempts are added by the tests
  OT-0002  proposed, a complete card
  OT-0003  proposed, nothing filled in; the title holds a script tag
  OT-0004  hold-hardware
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
sys.dont_write_bytecode = True

from oqlib import bench, core as real, life, site, views  # noqa: E402

SCRIPT = '<script>alert("oq-xss")</script>'
WORD = "XYXYZXZYXYIXZYXZYXZZYX"                      # the reference answer
RESULT = "The word with 22 slots reaches order three and no letter can be dropped."
PRIVATE_MARK = "PRIVATE-CASE-MARKER-7f3a91"
KEY_MARK = "KEY-FOLDER-MARKER-c04be2"
FINDING_MARK = "The bound in step 4 uses the wrong sign for the third moment."
TIME = "2026-12-23T00:00:00Z"

CHECK = '''import json, sys, pathlib
p = pathlib.Path(sys.argv[1]) / "answer.json"
try:
    a = json.loads(p.read_text())
    n, w = a["n"], a["word"]
    ok = isinstance(n, int) and isinstance(w, str) and len(w) == n and set(w) <= set("IXYZ") and n > 0
except Exception:
    ok, n = False, None
level = 0 if not ok or n >= 32 else 1 if n >= 28 else 2 if n >= 24 else 3
print(json.dumps({"valid": ok, "level": level if ok else 0, "score": n if ok else None, "improves_record": bool(ok and level), "message": "checked"}))
'''


def put(path, x):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def card(n, title, **kw):
    c = {"id": "OT-%04d" % n, "slug": "q%d" % n, "title": title, "domain": "shadows", "profile": "witness", "status": "proposed", "priority": 1,
         "origin": {"legacy_id": None, "collection": "test", "source": None, "literature": None}, "poser": None, "statement": "Find the shortest word.", "next_step": None,
         "open_part": None, "known": [], "answer_type": None,
         "acceptance": {"checker": None, "rule": None, "upper_certificate": None, "lower_certificate": None, "improvement_threshold": None, "python": "system", "check_minutes": 1},
         "falsifier": None, "metric": None, "milestones": None, "budget": None, "hardware": "none", "vacuity_check": None, "notes_for_solver": None, "related": [], "legacy_results": [], "refs": []}
    c.update(kw)
    return c


def complete():
    return dict(
        poser={"agent": "poser-1", "family": "anthropic", "session": "poser-session"}, answer_type="word",
        acceptance={"checker": "checker/check.py", "rule": "The checker replays the word.", "upper_certificate": None, "lower_certificate": None, "improvement_threshold": 1,
                    "python": "system", "check_minutes": 1, "verifier": "optional", "inputs": []},
        falsifier="A shorter word exists.", vacuity_check="The empty word fails.", metric={"text": "Fewer slots win.", "name": "slots", "direction": "min", "unit": "slots"},
        milestones={"L1": "31 slots or fewer.", "L2": "27 slots or fewer.", "L3": "23 slots or fewer.", "L4": "The same for order four."},
        budget={"class": "S", "ram_gib": 2, "wall_minutes": 45, "colab": False})


class FakeCore:
    """The core API of the contract, on a temp folder. `states` holds what core would derive."""

    def __init__(self, root):
        self._root, self.log, self.atts = Path(root), [], {}

    def __getattr__(self, name):
        return getattr(real, name)

    def root(self):
        env = os.environ.get("OQ_ROOT")
        return Path(env) if env else self._root

    def questions(self):
        out = []
        for p in sorted((self.root() / "questions").glob("*/question.json")):
            out.append(dict(json.loads(p.read_text(encoding="utf-8")), _dir=p.parent))
            if (p.parent / "FROZEN.json").is_file():
                out[-1]["state"] = "open"
        return out

    def question(self, qid):
        for c in self.questions():
            if c["id"] == qid:
                return c
        raise self.OqError("no question " + qid)

    def attempts(self, qid):
        return self.atts.get(qid, [])

    def events(self):
        return self.log

    def append_event(self, kind, ref, actor, data):
        self.log.append({"seq": len(self.log) + 1, "utc": TIME, "kind": kind, "ref": ref, "actor": actor, "data": data})
        return self.log[-1]


class Repo(unittest.TestCase):
    """A temp repo. views, bench and site run on FakeCore."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="oq-views-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.core = FakeCore(self.root)
        for target in (views, bench, site, life):
            self.patch(target, "core", self.core)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("OQ_ROOT", None)
        put(self.root / "legacy/domains.json", {"shadows": "Classical Shadows & Randomized Measurements"})
        put(self.root / "legacy/results.jsonl", json.dumps({"id": "R01", "claim": "Old claim " + SCRIPT, "tag": "[SIM-MODEL]", "outcome": "negative", "audit": "pending", "check": "x", "where": "studies/x",
                                                            "questions": ["OT-0001"], "refs": [{"repo": "literature-baseline", "path": "x"}]}) + "\n")
        self.q1 = self.make(card(1, "Shortest word", **complete()), checker=True)
        self.make(card(2, "Shortest word for two qubits", **complete()), checker=True)
        self.make(card(3, "Bad " + SCRIPT + " | title", refs=[{"text": "bad link", "url": 'javascript:alert("oq-xss")'}]))
        self.make(card(4, "A device question", status="hold-hardware", profile="device-run"))
        put(self.q1 / "FROZEN.json", {"question_sha256": sha(self.q1 / "question.json"), "checker_sha256": self.core.tree_sha256(self.q1 / "checker"), "approver": "user", "approval": "open it", "time": TIME})
        self.core.append_event("question.opened", "OT-0001", "user", {"approval": "open it", "sha256": sha(self.q1 / "FROZEN.json")})

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def make(self, c, checker=False):
        d = self.root / "questions" / ("%s-%s" % (c["id"], c["slug"]))
        put(d / "question.json", c)
        if checker:
            put(d / "checker/check.py", CHECK)
            put(d / "checker/ANSWER_FORMAT.md", "`answer.json`: {\"n\": integer, \"word\": letters I X Y Z}\n")
            for name, a, want in (("good", {"n": 30, "word": "XY" * 15}, (True, 1)), ("empty", {}, (False, 0)), ("trivial", {"n": 0, "word": ""}, (False, 0)),
                                  ("overclaim", {"n": 20, "word": "XY"}, (False, 0)), ("malformed", {"n": "x"}, (False, 0))):
                put(d / "checker/cases" / name / "answer.json", a)
                put(d / "checker/cases" / name / "expect.json", {"valid": want[0], "level": want[1]})
            put(d / "checker/cases_private/best/answer.json", {"n": 26, "word": "XZ" * 13, "note": PRIVATE_MARK})
            put(d / "checker/cases_private/best/expect.json", {"valid": True, "level": 2})
        return d

    def attempt(self, name, level=1, state="accepted", word=None, score=None, status="reviewed", claim="partial", gained=None, tokens=1000, findings=(), result=None, ends=(), family="openai", ok=True, **extra):
        """Files of one attempt, the state that core would derive, and its events. A revoked one was accepted first."""
        d, ref, word = self.q1 / "attempts" / name, "OT-0001/" + name, word or ("XYZI" * 9)[:30]
        put(d / "answer.json", {"n": len(word), "word": word})
        put(d / "ANSWER.md", "## Result\n%s\n\n## Analysis\nCounting.\n\n## What is not claimed\nNothing about order four. /Users/somebody/data\n\n## Open ends\n%s" % (
            result or "A word with %d slots passes %s." % (len(word), name), "".join("- %s\n" % e for e in ends)))
        dec = {"outcome": "accepted" if state in ("accepted", "revoked") else state, "level": level, "grade": "C", "verification": status, "qualifiers": [], "round": 1, "score": score, "points_gained": gained,
               "rule_items": [{"name": n, "ok": ok} for n in ("check", "not a duplicate", "review", "no open finding")], "created": TIME, "reason": "by rule"}
        if state not in ("submitted", "checked"):
            put(self.q1 / "decisions" / (name + "-D01.json"), dec)
            self.core.append_event("decision.made", ref, "editor", {"outcome": dec["outcome"]})
        rev = {"id": name + "-R01", "reviewer": {"name": "r", "model": "claude-x", "family": "anthropic", "session": "secret-session-id"}, "verdict": "confirm" if state == "accepted" else "reject", "level_confirmed": level,
               "recomputed": [{"claim": "slots of " + word, "decisive": True, "author_value": len(word), "reviewer_value": len(word), "agrees": True}],
               "findings": [{"id": "%s/R01/F%02d" % (ref, i), "severity": "blocker", "status": "open", "text": t} for i, t in enumerate(findings, 1)], "doubts": "Doubt " + SCRIPT}
        a = {"_dir": d, "question": "OT-0001", "agent": {"name": "solver", "model": "m " + SCRIPT, "family": family, "session": "secret-session-id"}, "claim_type": claim, "cost": {"tokens": tokens, "wall_minutes": 5},
             "created": TIME, "seal": "ab" * 32, "state": state, "level": level, "verification": status, "grade": "C", "check": {"id": name + "-K01", "result": "pass", "items": [{"name": "seal", "ok": True}], "verdict": {"score": score}},
             "reviews": [] if state in ("submitted", "checked") else [rev], "decision": None if state in ("submitted", "checked") else dec}
        a.update(extra)
        self.core.atts.setdefault("OT-0001", []).append(a)
        return a

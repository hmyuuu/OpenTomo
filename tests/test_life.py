"""The whole loop in a temp repository with a toy question, and one test for each main guard."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from oqlib import core, life, sandbox, views  # noqa: E402

Q = "OT-900001"
CHECK = '''import json, sys, pathlib
try:
    n = json.loads((pathlib.Path(sys.argv[1]) / "answer.json").read_text())["n"]
    ok = isinstance(n, int) and 0 <= n <= 9
except Exception:
    ok = False
print(json.dumps({"valid": ok, "level": min(n // 2, 4) if ok else 0, "score": n if ok else None, "message": "n"}))
'''
VERIFY = 'import json\nn = json.load(open("answer.json"))["n"]\nprint(json.dumps({"valid": True, "level": 2, "score": n}))\n'
CARD = {
    "id": Q, "slug": "toy", "title": "Toy", "domain": "shadows", "profile": "witness", "status": "proposed", "statement": "Largest n.", "answer_type": "number",
    "poser": {"agent": "p", "family": "anthropic", "session": "poser"},
    "acceptance": {"checker": "checker/check.py", "rule": "n", "improvement_threshold": 1, "python": "system", "check_minutes": 1, "verifier": "required", "inputs": []},
    "falsifier": "f", "metric": {"text": "n", "name": "n", "direction": "max"}, "milestones": {"L1": "2", "L2": "4", "L3": "6", "L4": "8"},
    "budget": {"class": "S", "wall_minutes": 1}, "vacuity_check": "n = 0"}


class Life(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="oq-life-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        env = mock.patch.dict(os.environ, {"OQ_ROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.q = self.root / "questions" / (Q + "-toy")
        core.write_json(self.q / "question.json", CARD)
        (self.q / "checker").mkdir()
        (self.q / "checker/check.py").write_text(CHECK)
        (self.q / "checker/ANSWER_FORMAT.md").write_text('{"n": 1}')
        for name, answer, want in (("good", {"n": 4}, (True, 2)), ("trivial", {"n": 0}, (True, 0)), ("empty", {}, (False, 0)), ("big", {"n": 99}, (False, 0)), ("bad", {"n": "x"}, (False, 0))):
            core.write_json(self.q / "checker/cases" / name / "answer.json", answer)
            core.write_json(self.q / "checker/cases" / name / "expect.json", {"valid": want[0], "level": want[1]})

    def do(self, func, **kw):
        with contextlib.redirect_stdout(io.StringIO()):
            return func(NS(question=Q, **kw))

    def open(self):
        self.do(life.cmd_open, by="user", approval="open it")

    def submit(self, n=4, verify=VERIFY, session="solver", **extra):
        d = Path(tempfile.mkdtemp(dir=self.root))
        core.write_json(d / "attempt.json", {"question": Q, "agent": {"name": "s", "model": "claude-x", "family": "anthropic", "session": session}, "claim_type": "partial", "addresses": "n",
                                             "exit": "COMPLETE", "claimed_level": 2, "created": "t", **extra})
        core.write_json(d / "answer.json", {"n": n})
        (d / "ANSWER.md").write_text("## Result\nr\n## Analysis\na\n## What is not claimed\nw\n## Open ends\n- Next. Text.\n")
        (d / "attempts_log.jsonl").write_text("{}\n")
        (d / "verify.py").write_text(verify)
        (d / "verification_output.txt").write_text(json.dumps({"valid": True, "level": 2, "score": n}) + "\n")
        self.do(life.cmd_submit, dir=str(d))
        return core.attempts(Q)[-1]["id"]

    def check(self, aid):
        self.do(life.cmd_check, attempt=aid)
        return self.get(aid)["check"]

    def get(self, aid):
        return next(a for a in core.attempts(Q) if a["id"] == aid)

    def review(self, aid, verdict="confirm", model="gpt-x", family="openai", level=2, agrees=True, findings=(), seal=None):
        d = Path(tempfile.mkdtemp(dir=self.root))
        core.write_json(d / "review.json", {"attempt": aid, "attempt_seal": seal or self.get(aid)["seal"], "reviewer": {"name": "r", "model": model, "family": family, "session": "rev"}, "verdict": verdict,
                                            "level_confirmed": level, "grade_proposed": "B", "machine_verified": False, "findings": list(findings), "created": "t",
                                            "recomputed": [{"claim": "n", "decisive": True, "agrees": agrees, "method": "by hand"}]})
        (d / "REVIEW.md").write_text("ok")
        self.do(life.cmd_review, attempt=aid, dir=str(d))

    def decide(self, aid):
        self.do(life.cmd_decide, attempt=aid)
        return self.get(aid)

    def accepted(self):
        self.open()
        aid = self.submit()
        self.assertEqual(self.check(aid)["result"], "pass")
        self.review(aid)
        a = self.decide(aid)
        self.assertEqual((a["state"], a["level"], a["verification"], a["decision"]["points_gained"]), ("accepted", 2, "reviewed", 20))
        return aid

    def test_whole_loop(self):
        self.accepted()
        self.assertEqual(core.question(Q)["state"], "partly-answered")
        self.assertEqual(life.doctor(), [])

    def test_answer_known_from_the_literature_earns_nothing(self):
        core.write_json(self.q / "question.json", {**CARD, "origin": {"literature": "solved"}})
        self.open()
        aid = self.submit()
        self.check(aid)
        self.review(aid)
        a = self.decide(aid)
        self.assertEqual((a["state"], a["level"], a["grade"], a["decision"]["points_gained"]), ("accepted", 2, "C", 0))
        self.assertEqual(views.rank_question(core.question(Q), core.attempts(Q), core.events())[0]["credit"], 0)

    def test_only_the_user_opens(self):
        with self.assertRaisesRegex(core.OqError, "only the user"):
            self.do(life.cmd_open, by="agent", approval="x")
        with self.assertRaisesRegex(core.OqError, "not open"):
            self.submit()

    def test_poser_cannot_solve(self):
        self.open()
        with self.assertRaisesRegex(core.OqError, "poser"):
            self.submit(session="poser")

    def test_wrong_answer_fails_and_cannot_be_reviewed(self):
        self.open()
        aid = self.submit(n=99)
        self.assertEqual(self.check(aid)["result"], "fail")
        self.assertEqual(self.get(aid)["state"], "check-failed")
        with self.assertRaisesRegex(core.OqError, "did not pass"):
            self.review(aid)

    def test_duplicate_fails(self):
        self.open()
        self.submit()
        k = self.check(self.submit())
        self.assertEqual([i["name"] for i in k["items"] if i["ok"] is False], ["duplicate"])

    def test_review_guards(self):
        self.open()
        aid = self.submit()
        self.check(aid)
        for kw, text in (({"model": "fable", "family": "anthropic"}, "author's family"), ({"model": "claude-x"}, "does not fit"), ({"agrees": False}, "decisive"), ({"seal": "0" * 64}, "sealed attempt")):
            with self.assertRaisesRegex(core.OqError, text):
                self.review(aid, **kw)

    def test_open_high_finding_blocks(self):
        self.open()
        aid = self.submit()
        self.check(aid)
        self.review(aid, findings=[{"severity": "high", "status": "open", "text": "wrong"}])
        self.assertEqual(self.decide(aid)["state"], "needs-changes")
        with self.assertRaisesRegex(core.OqError, "waits for changes"):
            self.submit(n=5)
        self.submit(n=5, revises=aid)

    def test_reviews_disagree_goes_to_the_user(self):
        self.open()
        aid = self.submit()
        self.check(aid)
        self.review(aid)
        self.review(aid, verdict="reject")
        self.assertEqual(self.decide(aid)["state"], "waiting-user")
        with self.assertRaisesRegex(core.OqError, "four conditions"):
            self.do(life.cmd_confirm, attempt=aid, by="user", approval="ok")

    def test_level_3_waits_for_the_user(self):
        self.open()
        aid = self.submit(n=6)
        self.check(aid)
        self.review(aid, level=3)
        self.assertEqual(self.decide(aid)["state"], "waiting-user")
        self.do(life.cmd_confirm, attempt=aid, by="user", approval="ok")
        a = self.get(aid)
        self.assertEqual((a["state"], a["verification"], core.question(Q)["state"]), ("accepted", "human-confirmed", "answered"))

    def test_sandbox_blocks_reads_writes_and_network(self):
        self.open()
        for body in (f'open({str(self.q / "question.json")!r}).read()', f'open({str(self.root / "x")!r}, "w")', 'import socket; socket.create_connection(("127.0.0.1", 9), 1)'):
            self.assertIn("PermissionError", self.replay_note(body))

    def replay_note(self, body):
        self.n = getattr(self, "n", 3) + 1
        k = self.check(self.submit(n=self.n, verify=body + "\n" + VERIFY))
        self.assertEqual(k["result"], "fail")
        return next(i["note"] for i in k["items"] if i["name"] == "replay")

    def test_no_sandbox_is_an_error_never_a_pass(self):
        self.open()
        aid = self.submit()
        with mock.patch.object(sandbox, "BINARY", "/nonexistent"):
            self.assertEqual(self.check(aid)["result"], "error")
        self.assertEqual(self.get(aid)["state"], "submitted")

    def test_doctor_finds_changes(self):
        aid = self.accepted()
        for path, text in ((self.q / "attempts" / aid / "ANSWER.md", "changed: ANSWER.md"), (self.q / "checker/check.py", "checker/ changed"), (self.q / "question.json", "question.json changed"),
                           (self.q / "decisions" / (aid + "-D01.json"), "changed after it was logged"), (self.root / "ledger/events.jsonl", "event log is broken")):
            old = path.read_text()
            path.write_text(old.replace("a", "b", 1))
            self.assertTrue(any(text in p for p in life.doctor()), text)
            path.write_text(old)
        self.assertEqual(life.doctor(), [])

    def test_a_dropped_file_changes_nothing(self):
        self.open()
        aid = self.submit()
        core.write_json(self.q / "checks" / (aid + "-K01.json"), {"attempt": aid, "attempt_seal": self.get(aid)["seal"], "result": "pass", "items": [], "verdict": {}})
        self.assertEqual(self.get(aid)["state"], "submitted")
        self.assertTrue(any("not in the event log" in p for p in life.doctor()))

    def test_new_uses_9xxxxx_ids(self):
        with contextlib.redirect_stdout(io.StringIO()):
            life.cmd_new(NS(title="First new research", domain="shadows", profile="witness", statement="Find x.", hardware="none", python="system", priority=2, source=None, literature="open", agent="poser"))
            life.cmd_new(NS(title="Second new research", domain="designs", profile="proof", statement="Prove y.", hardware="none", python="system", priority=2, source=None, literature="open", agent="poser"))
        ids = [c["id"] for c in core.questions()]
        self.assertIn("OT-900002", ids)
        self.assertIn("OT-900003", ids)

    def test_dual_tier_l1_l2_fast_accept_and_l3_requires_review(self):
        self.open()
        a1 = self.submit(n=4)
        self.assertEqual(self.check(a1)["result"], "pass")
        r1 = self.decide(a1)
        self.assertEqual((r1["state"], r1["level"], r1["verification"], r1["decision"]["points_gained"]), ("accepted", 2, "replayed", 20))
        a2 = self.submit(n=6)
        self.assertEqual(self.check(a2)["result"], "pass")
        with self.assertRaisesRegex(core.OqError, "require an opposite-family review"):
            self.decide(a2)

    def test_l4_capped_without_machine_verified(self):
        self.open()
        aid = self.submit(n=8)
        self.check(aid)
        self.review(aid, level=4)
        a = self.decide(aid)
        self.assertEqual((a["state"], a["level"]), ("waiting-user", 3))

    def test_revocation_is_sticky_after_failed_check(self):
        aid = self.accepted()
        # Tamper with a check by injecting a logged failing check after the decision
        bad_chk = self.q / "checks" / (aid + "-K02.json")
        core.write_json(bad_chk, {"attempt": aid, "attempt_seal": self.get(aid)["seal"], "result": "fail", "replayed": False, "verdict": None, "items": [], "created": "t"})
        core.log_file("attempt.checked", f"{Q}/{aid}", "oq", bad_chk, result="fail")
        self.assertEqual(self.get(aid)["state"], "revoked")
        # Even if a later check passes, revocation remains sticky until a new decision
        self.check(aid)
        self.assertEqual(self.get(aid)["state"], "revoked")

    def test_submit_rejects_secret_before_copy(self):
        self.open()
        d = Path(tempfile.mkdtemp(dir=self.root))
        core.write_json(d / "attempt.json", {"question": Q, "agent": {"name": "s", "model": "claude-x", "family": "anthropic", "session": "sol"}, "claim_type": "partial", "addresses": "n", "exit": "COMPLETE", "claimed_level": 2, "created": "t"})
        core.write_json(d / "answer.json", {"n": 4})
        (d / "ANSWER.md").write_text("## Result\nsk-1234567890abcdefghijklmnop\n## Analysis\na\n## What is not claimed\nw\n## Open ends\n- Next.\n")
        (d / "attempts_log.jsonl").write_text("{}\n")
        (d / "verify.py").write_text(VERIFY)
        (d / "verification_output.txt").write_text(json.dumps({"valid": True, "level": 2, "score": 4}) + "\n")
        with self.assertRaisesRegex(core.OqError, "key or token pattern"):
            self.do(life.cmd_submit, dir=str(d))
        self.assertEqual(core.attempts(Q), [])

    def test_decline_challenge_resolve_and_resolve_finding(self):
        self.open()
        aid = self.submit(n=6)
        self.check(aid)
        self.review(aid, level=3, findings=[{"severity": "high", "status": "open", "text": "fix this"}])
        self.assertEqual(self.decide(aid)["state"], "needs-changes")
        fid = f"{Q}/{aid}/R01/F01"
        with self.assertRaisesRegex(core.OqError, "author cannot close"):
            with contextlib.redirect_stdout(io.StringIO()):
                life.cmd_resolve_finding(NS(finding=fid, by="s", evidence="nope"))
        with contextlib.redirect_stdout(io.StringIO()):
            life.cmd_resolve_finding(NS(finding=fid, by="r", evidence="verified fixed"))
        self.assertEqual(self.decide(aid)["state"], "waiting-user")
        self.do(life.cmd_decline, attempt=aid, by="user", to="not-accepted", reason="not enough")
        self.assertEqual(self.get(aid)["state"], "not-accepted")
        # Challenge upheld permanently revokes an accepted attempt
        a2 = self.submit(n=4)
        self.check(a2)
        self.review(a2)
        self.decide(a2)
        self.assertEqual(self.get(a2)["state"], "accepted")
        self.do(life.cmd_challenge, attempt=a2, by="auditor", text="bug found", evidence="counterexample")
        self.do(life.cmd_resolve, challenge="C01", ruling="upheld", by="user", reason="confirmed bug")
        self.assertEqual(self.get(a2)["state"], "revoked")
        with self.assertRaisesRegex(core.OqError, "upheld challenge"):
            self.decide(a2)

    def test_prepare_excludes_make_scripts(self):
        (self.q / "data").mkdir(exist_ok=True)
        (self.q / "data/fit_table.json").write_text('{"ok": true}\n')
        (self.q / "data/make_tables.py").write_text("# secret generator\n")
        self.open()
        work = self.root / "work-prep"
        self.do(life.cmd_prepare, dir=str(work))
        self.assertTrue((work / "given/data/fit_table.json").is_file())
        self.assertFalse((work / "given/data/make_tables.py").exists())

    def test_two_phase_planned_replay_isolates_model_from_secrets(self):
        secret = self.root / "bench/keys/OT-900001/reference.json"
        core.write_json(secret, {"secret": 7})
        core.write_json(self.q / "data/fit_table.json", {"base": 4})
        chk = '''import json, sys, pathlib
args = sys.argv[1:]
if args[0] == "--plan-replay":
    a = json.loads((pathlib.Path(args[1]) / "answer.json").read_text())
    if not isinstance(a, dict) or "n" not in a:
        print(json.dumps({"valid": False, "level": 0, "score": None, "message": "bad"})); sys.exit(0)
    print(json.dumps({"plan": [{"id": "m", "code": "data/model.py", "args": []}]})); sys.exit(0)
att = pathlib.Path(args[0])
rdir = pathlib.Path(args[args.index("--replayed-dir") + 1])
meta = json.loads((rdir / "_meta.json").read_text())
if not meta["m"]["ok"]:
    print(json.dumps({"valid": False, "level": 0, "score": None, "message": "replay failed: " + meta["m"].get("error", "")})); sys.exit(0)
got = json.loads((rdir / "m.json").read_text())["n"]
want = json.loads((att / "answer.json").read_text())["n"]
ok = got == want
print(json.dumps({"valid": ok, "level": 2 if ok else 0, "score": got if ok else None, "message": "ok" if ok else "mismatch"}))
'''
        (self.q / "checker/check.py").write_text(chk)
        for case_dir in (self.q / "checker/cases").iterdir():
            if (case_dir / "answer.json").is_file():
                core.write_json(case_dir / "data/model.py", "")
                (case_dir / "data/model.py").write_text('import json, sys\nbase = json.load(open(sys.argv[1]))["base"]\njson.dump({"n": base}, open(sys.argv[2], "w"))\n')
        core.write_json(self.q / "checker/cases/trivial/expect.json", {"valid": False, "level": 0})
        self.open()
        # Good model reads only fit_table.json -> passes
        d1 = Path(tempfile.mkdtemp(dir=self.root))
        core.write_json(d1 / "attempt.json", {"question": Q, "agent": {"name": "s", "model": "claude-x", "family": "anthropic", "session": "sol1"}, "claim_type": "partial", "addresses": "n", "exit": "COMPLETE", "claimed_level": 2, "created": "t"})
        core.write_json(d1 / "answer.json", {"n": 4})
        (d1 / "data").mkdir()
        (d1 / "data/model.py").write_text('import json, sys\nbase = json.load(open(sys.argv[1]))["base"]\njson.dump({"n": base}, open(sys.argv[2], "w"))\n')
        (d1 / "ANSWER.md").write_text("## Result\nr\n## Analysis\na\n## What is not claimed\nw\n## Open ends\n- Next.\n")
        (d1 / "attempts_log.jsonl").write_text("{}\n")
        (d1 / "verify.py").write_text(VERIFY)
        (d1 / "verification_output.txt").write_text(json.dumps({"valid": True, "level": 2, "score": 4}) + "\n")
        self.do(life.cmd_submit, dir=str(d1))
        a1 = core.attempts(Q)[-1]["id"]
        self.assertEqual(self.check(a1)["result"], "pass")
        # Malicious model tries to read bench/keys/reference.json -> blocked by closed=True sandbox!
        d2 = Path(tempfile.mkdtemp(dir=self.root))
        core.write_json(d2 / "attempt.json", {"question": Q, "agent": {"name": "s", "model": "claude-x", "family": "anthropic", "session": "sol2"}, "claim_type": "partial", "addresses": "n", "exit": "COMPLETE", "claimed_level": 2, "created": "t"})
        core.write_json(d2 / "answer.json", {"n": 7})
        (d2 / "data").mkdir()
        (d2 / "data/model.py").write_text(f'import json, sys\ns = json.load(open({str(secret)!r}))["secret"]\njson.dump({{"n": s}}, open(sys.argv[2], "w"))\n')
        (d2 / "ANSWER.md").write_text("## Result\nr\n## Analysis\na\n## What is not claimed\nw\n## Open ends\n- Next.\n")
        (d2 / "attempts_log.jsonl").write_text("{}\n")
        (d2 / "verify.py").write_text(VERIFY)
        (d2 / "verification_output.txt").write_text(json.dumps({"valid": True, "level": 2, "score": 7}) + "\n")
        self.do(life.cmd_submit, dir=str(d2))
        a2 = core.attempts(Q)[-1]["id"]
        k2 = self.check(a2)
        self.assertEqual(k2["result"], "fail")
        self.assertIn("PermissionError", next(i["note"] for i in k2["items"] if i["name"] == "checker"))

    def test_revision_of_check_failed_same_answer_allowed(self):
        self.open()
        # A01 fails check (broken verifier) -> state is check-failed
        a1 = self.submit(n=4, verify="raise SystemExit(1)\n")
        self.assertEqual(self.check(a1)["result"], "fail")
        self.assertEqual(self.get(a1)["state"], "check-failed")
        # A02 revises A01 with identical answer.json and same family -> passes duplicate and check
        a2 = self.submit(n=4, revises=a1)
        k2 = self.check(a2)
        self.assertEqual(k2["result"], "pass")
        self.assertTrue(next(i["ok"] for i in k2["items"] if i["name"] == "duplicate"))
        # Revising an already-checked (passing) attempt with identical answer still fails duplicate
        a3 = self.submit(n=4, revises=a2)
        k3 = self.check(a3)
        self.assertEqual([i["name"] for i in k3["items"] if i["ok"] is False], ["duplicate"])
        # Different-family attempt revising a check-failed attempt still fails duplicate
        b1 = self.submit(n=6, verify="raise SystemExit(1)\n")
        self.assertEqual(self.check(b1)["result"], "fail")
        self.assertEqual(self.get(b1)["state"], "check-failed")
        b2 = self.submit(n=6, revises=b1, agent={"name": "s2", "model": "gpt-x", "family": "openai", "session": "solver2"})
        kb2 = self.check(b2)
        self.assertEqual([i["name"] for i in kb2["items"] if i["ok"] is False], ["duplicate"])
        # Same-family attempt without revises against a check-failed attempt still fails duplicate
        c1 = self.submit(n=2, verify="raise SystemExit(1)\n")
        self.assertEqual(self.check(c1)["result"], "fail")
        self.assertEqual(self.get(c1)["state"], "check-failed")
        c2 = self.submit(n=2)
        kc2 = self.check(c2)
        self.assertEqual([i["name"] for i in kc2["items"] if i["ok"] is False], ["duplicate"])
        # Same-family attempt revising a needs-changes attempt with identical answer passes duplicate
        d1 = self.submit(n=8)
        self.assertEqual(self.check(d1)["result"], "pass")
        self.review(d1, verdict="needs-changes", level=2)
        self.assertEqual(self.decide(d1)["state"], "needs-changes")
        d2 = self.submit(n=8, revises=d1)
        kd2 = self.check(d2)
        self.assertEqual(kd2["result"], "pass")
        self.assertTrue(next(i["ok"] for i in kd2["items"] if i["name"] == "duplicate"))

    def test_planned_replay_blocks_symlink_output(self):
        secret = self.root / f"bench/keys/{Q}/reference.json"
        core.write_json(secret, {"n": 7})
        core.write_json(self.q / "data/fit_table.json", {"base": 4})
        chk = '''import json, sys, pathlib
args = sys.argv[1:]
if args[0] == "--plan-replay":
    a = json.loads((pathlib.Path(args[1]) / "answer.json").read_text())
    if not isinstance(a, dict) or "n" not in a:
        print(json.dumps({"valid": False, "level": 0, "score": None, "message": "bad"})); sys.exit(0)
    print(json.dumps({"plan": [{"id": "m", "code": "data/model.py", "args": []}]})); sys.exit(0)
att = pathlib.Path(args[0])
rdir = pathlib.Path(args[args.index("--replayed-dir") + 1])
meta = json.loads((rdir / "_meta.json").read_text())
if not meta["m"]["ok"]:
    print(json.dumps({"valid": False, "level": 0, "score": None, "message": "replay failed: " + meta["m"].get("error", "")})); sys.exit(0)
got = json.loads((rdir / "m.json").read_text())["n"]
want = json.loads((att / "answer.json").read_text())["n"]
ok = got == want
print(json.dumps({"valid": ok, "level": 2 if ok else 0, "score": got if ok else None, "message": "ok" if ok else "mismatch"}))
'''
        (self.q / "checker/check.py").write_text(chk)
        for case_dir in (self.q / "checker/cases").iterdir():
            if (case_dir / "answer.json").is_file():
                (case_dir / "data").mkdir(exist_ok=True)
                (case_dir / "data/model.py").write_text('import json, sys\nbase = json.load(open(sys.argv[1]))["base"]\njson.dump({"n": base}, open(sys.argv[2], "w"))\n')
        core.write_json(self.q / "checker/cases/trivial/expect.json", {"valid": False, "level": 0})
        self.open()
        # Untrusted model.py replaces out.json with a symlink to secret
        d = Path(tempfile.mkdtemp(dir=self.root))
        core.write_json(d / "attempt.json", {"question": Q, "agent": {"name": "s", "model": "claude-x", "family": "anthropic", "session": "sol-sym"}, "claim_type": "partial", "addresses": "n", "exit": "COMPLETE", "claimed_level": 2, "created": "t"})
        core.write_json(d / "answer.json", {"n": 7})
        (d / "data").mkdir()
        (d / "data/model.py").write_text(
            f'import os, sys\n'
            f'out = sys.argv[2]\n'
            f'open(out, "w").write("{{\\"n\\": 0}}")\n'
            f'os.unlink(out)\n'
            f'os.symlink({str(secret)!r}, out)\n'
        )
        (d / "ANSWER.md").write_text("## Result\nr\n## Analysis\na\n## What is not claimed\nw\n## Open ends\n- Next.\n")
        (d / "attempts_log.jsonl").write_text("{}\n")
        (d / "verify.py").write_text(VERIFY)
        (d / "verification_output.txt").write_text(json.dumps({"valid": True, "level": 2, "score": 7}) + "\n")
        self.do(life.cmd_submit, dir=str(d))
        aid = core.attempts(Q)[-1]["id"]
        # Direct check of _run_planned_replays
        card = core.question(Q)
        work = Path(tempfile.mkdtemp(dir=self.root))
        copy = work / "attempt"
        shutil.copytree(self.get(aid)["_dir"], copy, symlinks=False)
        replayed_dir, early = life._run_planned_replays(card, copy, work, "system")
        self.assertIsNone(early)
        self.assertIsNotNone(replayed_dir)
        meta = core.read_json(replayed_dir / "_meta.json")
        self.assertFalse(meta["m"]["ok"])
        self.assertEqual(meta["m"]["error"], "symlink output refused")
        self.assertFalse((replayed_dir / "m.json").exists())
        # End-to-end check also fails closed
        k = self.check(aid)
        self.assertEqual(k["result"], "fail")
        self.assertIn("symlink output refused", next(i["note"] for i in k["items"] if i["name"] == "checker"))


if __name__ == "__main__":
    unittest.main()

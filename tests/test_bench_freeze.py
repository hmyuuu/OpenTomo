"""Benchmark tasks, plans, runs and the leaderboard.

Acceptance cases, frozen 2026-12-23 before tools/oqlib/bench.py was written:

  F1  Freeze refuses: not accepted; revoked; status below `reviewed`; a failing checker case; a changed frozen card.
  F2  Leakage. No file in any task folder holds: the reference answer (whole, largest field, long strings), a line of its
      `## Result`, a private case, or anything from bench/keys/. The test plants unique markers in all four places.
      The test goes red when the copy filter or the scan is removed (both are removed in turn below).
  F3  A flawed attempt that contains the reference answer does not become a review task.
  F4  The card in TASK.md is the frozen one. Text added to other files after the freeze is not in it.
  F5  task.json has: id kind question frozen canary budget milestones baseline source_decision_sha256 open_book withdrawn.
  F6  Revoking the source marks its tasks `withdrawn`. A withdrawn task cannot be planned and is not on the leaderboard.
  P1  No run without a plan. A trial outside the plan, or a trial recorded twice, is refused.
  P2  Level and points come from the frozen checker's output. There is no option to type them in.
  P3  The score is the sum over the planned trials divided by the number of planned trials. Missing, failed and invalid runs are 0.
      Plan of 4 trials, one L3 run, one failed run: (50 + 0 + 0 + 0) / 4 = 12.5, marked incomplete.
  P4  The best run is never the score.
"""
import json
import unittest

from views_fixture import FINDING_MARK, KEY_MARK, PRIVATE_MARK, RESULT, WORD, Repo, bench, mock, put, views


class Freeze(Repo):
    def ready(self, **kw):
        self.attempt("A01", 1, state="not-accepted", findings=[FINDING_MARK])
        put(self.root / "bench/keys/OT-0001/hidden.json", {"seed": KEY_MARK})
        return self.attempt("A02", 3, word=WORD, score=22, result=RESULT, **kw)

    def texts(self):
        return {str(p.relative_to(self.root)): p.read_text() for p in (self.root / "bench/tasks").rglob("*") if p.is_file()}

    def assert_clean(self, texts):
        for name, t in texts.items():
            for secret in (WORD, RESULT, PRIVATE_MARK, KEY_MARK, FINDING_MARK):
                self.assertNotIn(secret, t, name)

    def test_f2_f4_f5_tasks_hold_no_answer(self):
        self.ready()
        made, _ = bench.freeze("OT-0001")
        self.assertEqual(made, ["BT-OT-0001-solve", "BT-OT-0001-review", "BT-OT-0001-extend"])
        t = self.texts()
        self.assertGreater(len(t), 20)
        self.assert_clean(t)
        self.assertIn(WORD, (self.root / "bench/keys/BT-OT-0001-solve/key.json").read_text())
        self.assertIn(FINDING_MARK, (self.root / "bench/keys/BT-OT-0001-review/key.json").read_text())
        task = json.loads(t["bench/tasks/BT-OT-0001-solve/task.json"])
        self.assertLessEqual({"id", "kind", "question", "frozen", "canary", "budget", "milestones", "baseline", "source_decision_sha256", "open_book", "withdrawn"}, set(task))
        self.assertIn("A shorter word exists.", t["bench/tasks/BT-OT-0001-solve/TASK.md"])

    def test_f2_red_without_the_guards(self):
        """Take the copy filter away: the scan stops the freeze. Take both away: the leak is there, and assert_clean sees it."""
        self.ready()
        with mock.patch.object(bench, "PRIVATE", set()):
            with mock.patch.object(bench, "public_text", lambda card: ""), self.assertRaisesRegex(self.core.OqError, "leak"):
                bench.freeze("OT-0001")
            self.assertEqual(self.texts(), {})
            with mock.patch.object(bench, "leak_scan", lambda *a: None):
                bench.freeze("OT-0001")
        with self.assertRaises(AssertionError):
            self.assert_clean(self.texts())

    def test_f3_a_flawed_copy_of_the_answer_is_no_review_task(self):
        self.attempt("A01", 3, state="needs-changes", word=WORD, findings=[FINDING_MARK])
        self.attempt("A02", 3, word=WORD, result=RESULT)
        made, notes = bench.freeze("OT-0001")
        self.assertNotIn("BT-OT-0001-review", made)
        self.assertIn("it holds a part of the accepted answer", notes[0])

    def test_f1_refusals(self):
        for state, status in (("not-accepted", "reviewed"), ("revoked", "reviewed"), ("accepted", "replayed")):
            self.core.atts.clear()
            self.attempt("A01", 1, state=state, status=status)
            with self.assertRaises(self.core.OqError):
                bench.freeze("OT-0001", "A01")
        self.core.atts.clear()
        self.attempt("A01", 1)
        case = self.q1 / "checker/cases/good/expect.json"
        old = case.read_text()
        put(case, {"valid": True, "level": 4})
        with self.assertRaisesRegex(self.core.OqError, "changed"):
            bench.freeze("OT-0001")
        with mock.patch.object(bench, "frozen", lambda c: None), self.assertRaisesRegex(self.core.OqError, "case cases/good"):
            bench.freeze("OT-0001")
        case.write_text(old)
        self.assertTrue(bench.freeze("OT-0001")[0])

    def test_f6_revoked_source_withdraws(self):
        a = self.ready()
        bench.freeze("OT-0001")
        a["state"] = "revoked"
        with self.assertRaisesRegex(self.core.OqError, "withdrawn"):
            bench.plan(["BT-OT-0001-solve"], "m", "openai", "high", "codex", 1)
        self.assertEqual(len(bench.leaderboard()["withdrawn"]), 3)


class Runs(Repo):
    def test_p1_to_p4(self):
        self.attempt("A01", 3, word=WORD)
        bench.freeze("OT-0001")
        t = "BT-OT-0001-solve"
        with self.assertRaises(self.core.OqError):
            bench.record("no-plan", t, 1, "crash")
        p = bench.plan([t], "m", "openai", "high", "codex", 4)["id"]
        put(self.root / "work/answer.json", {"n": 23, "word": "X" * 23})
        r = bench.record(p, t, 1, "COMPLETE", answer=self.root / "work")
        self.assertEqual((r["checker_output"]["level"], bench.points_of(r)), (3, (3, 50)))
        for trial in (1, 5):
            with self.assertRaises(self.core.OqError):
                bench.record(p, t, trial, "crash")
        bench.record(p, t, 2, "timeout")
        row = bench.leaderboard()["solver"][0]
        self.assertEqual((row["score"], row["planned"], row["recorded"], row["incomplete"]), (12.5, 4, 2, True))
        self.assertIn("2 of 4, incomplete", bench.leaderboard_md(bench.leaderboard()))
        self.assertEqual(views.score_of({"decision": {"score": True}}), None)


if __name__ == "__main__":
    unittest.main()

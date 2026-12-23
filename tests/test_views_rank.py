"""Ranking, board, ledger and spawn.

Acceptance cases, frozen 2026-12-23 before tools/oqlib/views.py was written (RULES.md "Grade and level"):

  R1  Credit = points(level) - points(reference level at the time of the decision), never below 0, in event order.
      L1, then L2, then L3 on one question earn 10, 10, 30. The sum is the points of the reference answer (50).
  R2  Ten L1 results on one question earn 10 points together.
  R3  A tie at the same level earns 0, also when its status or metric is better. It can still become the reference answer.
  R4  A `reproduction` earns 0, also when it is the first accepted result. It is a reference answer like any other.
      (Amended 13:35: the first draft said that it does not lower later credit. RULES.md makes no such exception.)
  R5  Only accepted attempts count. A revoked attempt earns 0, and the next result is credited against the reference before it.
  R6  Event order decides, not the attempt number: A02 accepted before A01 gets the first step.
  R7  Order on one question: level, status, metric (direction from the card), cost. Unknown metric or cost is last.
  R8  A stored `points_gained` that differs from the recomputed credit is reported, not hidden.
  R9  Credit is computed from core.attempts() and core.events() only. No stored table is read.

  B1  "Needs you" is computed: complete cards, waiting-user decisions, open challenges, hardware holds. An incomplete card is not in it.
  B2  `new_approach` reasons and every user action are on the board.
  B3  A script tag or a pipe in a title cannot change the structure of BOARD.md.
  L1  `ledger --check` passes after `ledger`, and fails when a file is missing or stale.
  S1  `spawn` makes at most 3 proposed cards per result, over all calls, with `origin` set. It refuses a result that is not accepted.
  S2  `spawn` refuses a duplicate title: case, punctuation and markup do not matter.
"""
import argparse
import json
import unittest

from views_fixture import SCRIPT, Repo, put, views


class Rank(Repo):
    def credit(self):
        rows = views.Snapshot().rank["OT-0001"]
        return {r["id"]: r["credit"] for r in rows}, [r["id"] for r in rows]

    def test_r1_credit_is_the_gain(self):
        for name, lv in (("A01", 1), ("A02", 2), ("A03", 3)):
            self.attempt(name, lv)
        self.assertEqual(self.credit(), ({"A01": 10, "A02": 10, "A03": 30}, ["A03", "A02", "A01"]))

    def test_r2_ten_l1_results_are_worth_10_points(self):
        for i in range(10):
            self.attempt("A%02d" % (i + 1), 1)
        self.assertEqual(sum(self.credit()[0].values()), 10)

    def test_r3_a_tie_earns_0_but_can_lead(self):
        self.attempt("A01", 2, score=26)
        self.attempt("A02", 2, score=26, status="machine-verified")
        self.assertEqual(self.credit(), ({"A01": 20, "A02": 0}, ["A02", "A01"]))

    def test_r4_reproduction_earns_0(self):
        self.attempt("A01", 2, claim="reproduction")
        self.attempt("A02", 3)
        self.assertEqual(self.credit()[0], {"A01": 0, "A02": 30})

    def test_r5_revoked_does_not_count(self):
        self.attempt("A01", 3, state="revoked")
        self.attempt("A02", 1)
        self.assertEqual(self.credit()[0], {"A02": 10})
        self.assertEqual([(a["points"], a["accepted"], a["revoked"]) for a in views.Snapshot().agents()], [(10, 1, 1)])

    def test_r6_event_order_decides(self):
        self.attempt("A02", 1)
        self.attempt("A01", 1)
        self.assertEqual(self.credit()[0], {"A02": 10, "A01": 0})

    def test_r7_metric_then_cost_unknown_last(self):
        self.attempt("A01", 1, score=None)
        self.attempt("A02", 1, score=30, tokens=None)
        self.attempt("A03", 1, score=30, tokens=9)
        self.attempt("A04", 1, score=29)
        self.assertEqual(self.credit()[1], ["A04", "A03", "A02", "A01"])

    def test_r8_a_wrong_stored_value_is_reported(self):
        self.attempt("A01", 1, gained=50)
        self.assertTrue(views.Snapshot().rank["OT-0001"][0]["differs"])
        self.assertIn("stored 50, recomputed 10", views.board_md(views.Snapshot()))


class Board(Repo):
    def test_b1_b2_needs_and_actions(self):
        self.attempt("A01", 3, state="waiting-user")
        self.attempt("A02", 1, state="waiting-user", ok=False)
        self.attempt("A03", 1, state="checked", new_approach="The old one used the wrong frame.")
        put(self.q1 / "challenges/C01.json", {"target": "OT-0001/A01", "text": "x", "status": "open"})
        snap = views.Snapshot()
        self.assertEqual([n["kind"] for n in views.needs_you(snap)], ["open", "grade-a", "dispute", "challenge", "hardware"])
        self.assertEqual(views.needs_you(snap)[0]["refs"], ["OT-0002"])        # OT-0003 is not complete
        md = views.board_md(snap)
        for text in ("wrong frame", "open it", "waits for a review by another family than openai"):
            self.assertIn(text, md)
        self.assertLess(md.index("## Needs you"), md.index("## New approaches"))

    def test_b3_markup_in_a_title_stays_text(self):
        put(self.q1 / "question.json", dict(json.loads((self.q1 / "question.json").read_text()), title="Bad " + SCRIPT + " | t"))
        self.attempt("A01", 1)
        md = views.board_md(views.Snapshot())
        self.assertNotIn("<script", md)
        self.assertIn("&lt;script&gt;", md)
        self.assertIn("\\| t", md)

    def test_l1_ledger_check(self):
        run = lambda check: views.cmd_ledger(argparse.Namespace(check=check))
        with self.assertRaises(self.core.OqError):
            run(True)
        run(False)
        run(True)
        self.attempt("A01", 1)
        with self.assertRaises(self.core.OqError):
            run(True)


class Spawn(Repo):
    def test_s1_s2(self):
        self.attempt("A01", 1, ends=["Does it hold at order four?", "`shortest`  WORD.", "Second end", "Third end", "Fourth end"])
        made, refused = views.spawn("OT-0001", "A01")
        self.assertEqual([c["id"] for c in made], ["OT-900001", "OT-900002", "OT-900003"])
        self.assertEqual([w for _, w in refused], ["same title as OT-0001", "a result gives at most 3 questions"])
        self.assertTrue(all(c["status"] == "proposed" and c["origin"]["attempt"] == "OT-0001/A01" for c in made))
        self.assertEqual(views.spawn("OT-0001", "A01")[0], [])                 # a second call adds nothing

    def test_s1_only_accepted(self):
        self.attempt("A01", 1, state="revoked", ends=["An end"])
        with self.assertRaises(self.core.OqError):
            views.spawn("OT-0001", "A01")


if __name__ == "__main__":
    unittest.main()

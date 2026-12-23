"""The site build.

Acceptance cases, frozen 2026-12-23 before tools/oqlib/site.py was written:

  H1  Escaping. A card title, an attempt section, a review finding and an agent name that hold
      `<script>`, `<img onerror=>`, a quote break-out or `javascript:` links render as text on every page.
      The test renders every route of the real app.js. It goes red when `esc` is replaced by the identity (done below).
  H2  A second layer: index.html has a content security policy with script-src 'self' and no inline script.
  W1  Withholding. When a question has a solve task, no site file holds the reference answer, a line of its `## Result`,
      or the free text of any review on it. Level, status, rank and the word "withheld" are shown.
      It goes red when the withhold switch is removed (done below).
  W2  A unique marker in checker/cases_private/ or bench/keys/ is in no site file. Red when the publish guard and the filter are removed.
  W3  No absolute home path, session id or private key is in a site file.
  A1  The swap is safe: when the build fails, the old site/ is unchanged.
  A2  Every `oq` command that join.txt names exists in the real parser. The base URL option reaches join.txt.
  E1  Honest empty states: no attempts, no tasks and no runs say so.
"""
import argparse
import json
import re
import shutil
import subprocess
import unittest

from views_fixture import FINDING_MARK, KEY_MARK, PRIVATE_MARK, REPO, RESULT, SCRIPT, WORD, Repo, bench, life, mock, put, site

NODE = shutil.which("node")


class Site(Repo):
    def texts(self):
        return {str(p.relative_to(self.root / "site")): p.read_text() for p in (self.root / "site").rglob("*") if p.is_file()}

    def render(self, app=None):
        r = subprocess.run([NODE, str(REPO / "tests/render_site.mjs"), str(self.root / "site")] + ([str(app)] if app else []), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def frozen_question(self):
        put(self.root / "bench/keys/OT-0001/hidden.json", {"seed": KEY_MARK})
        self.attempt("A01", 1, state="not-accepted", findings=[FINDING_MARK])
        self.attempt("A02", 3, word=WORD, score=22, result=RESULT)
        bench.freeze("OT-0001")

    @unittest.skipUnless(NODE, "node is not installed: the escaping test did not run")
    def test_h1_every_page_escapes(self):
        self.attempt("A01", 1, result="Result " + SCRIPT + " <img src=x onerror=alert(1)> \" onclick=\"alert(1)", findings=["Finding " + SCRIPT], ends=["End " + SCRIPT])
        site.build(demo=self.demo())
        danger = re.compile(r"<script|<img|<iframe|\son\w+=\"|href=\"javascript:", re.I)
        pages = self.render()
        self.assertEqual([r for r, h in pages.items() if danger.search(h)], [])
        for route in ("commons", "results", "board", "q/OT-0001", "q/OT-0003", "demo"):
            self.assertIn("&lt;script&gt;" if route != "demo" else "not in the real ledger", pages[route], route)
        src = (self.root / "site/app.js").read_text()                          # the same check without the guard is red
        bad = src.replace("function esc(s) {", "function esc(s) { return String(s == null ? \"\" : s);", 1)
        self.assertNotEqual(src, bad)
        put(self.root / "bad.js", bad)
        self.assertTrue(any(danger.search(h) for h in self.render(self.root / "bad.js").values()))

    def test_h2_policy(self):
        html = (REPO / "site_src/index.html").read_text()
        self.assertIn("script-src 'self'", html)
        self.assertEqual(re.findall(r"<script(?! src=)", html), [])

    def assert_withheld(self, texts):
        for name, t in texts.items():
            for secret in (WORD, RESULT, FINDING_MARK, PRIVATE_MARK, KEY_MARK):
                self.assertNotIn(secret, t, name)

    def test_w1_w2_w3_withholding(self):
        self.frozen_question()
        site.build("http://127.0.0.1:1")
        t = self.texts()
        self.assert_withheld(t)
        a = json.loads(t["data.json"])["questions"][0]["attempts"][0]
        self.assertEqual((a["id"], a["level"], a["rank"], a["withheld"], a["credit"]), ("A02", 3, 1, True, 50))
        self.assertNotIn("secret-session-id", "".join(t.values()))
        self.assertIn("http://127.0.0.1:1/data.json", t["join.txt"])
        if NODE:
            self.assertIn("answer withheld", self.render()["q/OT-0001"])

    def test_w1_only_a_solved_question_shows_its_answer(self):
        """`literature: solved` lifts the withholding. Any other value keeps it."""
        self.frozen_question()
        card = json.loads((self.q1 / "question.json").read_text())
        for value, shown in (("solved", True), ("open", False), (None, False)):
            card["origin"]["literature"] = value
            self.assertEqual(site.is_withheld(card, bench.tasks()), not shown, value)

    def test_w1_red_without_the_switch(self):
        """Without the withhold switch the publish guard stops the build. Without both, the answer text is on the site."""
        self.frozen_question()
        off = mock.patch.object(site, "attempt_view", lambda c, a, r, ch, hide, f=site.attempt_view: f(c, a, r, ch, False))
        with off, self.assertRaisesRegex(self.core.OqError, "would publish"):
            site.build()
        with off, mock.patch.object(site, "publish_guard", lambda *a: None):
            site.build()
        with self.assertRaises(AssertionError):
            self.assert_withheld(self.texts())

    def test_w2_guard_sees_private_text(self):
        put(self.root / "bench/keys/OT-0001/hidden.json", {"seed": KEY_MARK})
        for mark in (PRIVATE_MARK, KEY_MARK, "/Users/somebody/x", "-----BEGIN RSA PRIVATE KEY-----"):
            with self.assertRaisesRegex(self.core.OqError, "would publish"):
                site.publish_guard(site.views.Snapshot(), {"data.json": json.dumps({"x": "text " + mark})})

    def test_w3_home_paths_are_shortened(self):
        self.attempt("A01", 1)
        site.build()
        self.assertIn("~/data", self.texts()["data.json"])

    def test_a1_a_failed_build_keeps_the_old_site(self):
        site.build()
        old = self.texts()
        with mock.patch.object(site, "publish_guard", side_effect=self.core.OqError("no")), self.assertRaises(self.core.OqError):
            site.build("http://127.0.0.1:2")
        self.assertEqual(self.texts(), old)

    def test_a2_join_names_real_commands(self):
        text = (REPO / "site_src/join.txt").read_text()
        sub = argparse.ArgumentParser().add_subparsers()
        for m in (life, site.views, bench, site):
            m.register(sub)
        named = set(re.findall(r"tools/oq ([a-z-]+)", text))
        self.assertGreaterEqual(named, {"prepare", "submit", "check", "review", "validate"})
        self.assertEqual(named - set(sub.choices), set())

    def demo(self):
        d = self.root / "demo"
        shutil.copytree(self.root / "questions", d / "questions")
        return d

    @unittest.skipUnless(NODE, "node is not installed")
    def test_e1_empty_states(self):
        site.build()
        pages = self.render()
        for route, text in (("results", "No answer is accepted yet."), ("bench", "No runs yet."), ("bench", "No task is frozen yet."), ("q/OT-0002", "No attempts yet.")):
            self.assertIn(text, pages[route])
        self.assertNotIn("demo", pages)


if __name__ == "__main__":
    unittest.main()

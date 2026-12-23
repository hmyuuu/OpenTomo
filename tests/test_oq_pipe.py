"""Offline unit tests for OpenTomo rolling-pool orchestrator and private ghfs gate."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import oq_pipe  # noqa: E402
from oqlib import core, life  # noqa: E402


class OqPipeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="oq-pipe-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.env = mock.patch.dict(os.environ, {"OQ_ROOT": str(self.root)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_private_repo_gate_blocks_public(self):
        with self.assertRaisesRegex(core.OqError, "NOT private"):
            oq_pipe.assert_repo_private("owner/public-repo", allow_mock={"nameWithOwner": "owner/public-repo", "isPrivate": False, "visibility": "PUBLIC"})
        ok = oq_pipe.assert_repo_private("hmyuuu/OpenTomo", allow_mock={"nameWithOwner": "hmyuuu/OpenTomo", "isPrivate": True, "visibility": "PRIVATE"})
        self.assertTrue(ok["isPrivate"])

    def test_privacy_payload_scan_blocks_leaks(self):
        for bad in ("/Users/example/secret", "bench/keys/OT-900001/reference.json", "cases_private/good", "sk-1234567890abcdefghijklmnop", "lody://session/abc"):
            self.assertTrue(oq_pipe.audit_private_payload(bad), bad)
        self.assertEqual(oq_pipe.audit_private_payload("Clean summary for OT-900001: chi-square 31.2 at L2."), [])

    def test_pool_quotas_and_thin_prompt(self):
        pool = oq_pipe.load_pool(self.root)
        pool["queue"] = [
            {"track": "solve", "target": "OT-900001", "priority": 1},
            {"track": "solve", "target": "OT-900002", "priority": 1},
            {"track": "solve", "target": "OT-900003", "priority": 2},
            {"track": "poser", "target": "OT-900004", "priority": 2},
        ]
        popped = oq_pipe.pop_from_pool(self.root, pool, prepare=False)
        tracks = [p["track"] for p in popped]
        self.assertEqual(tracks.count("solve"), 2)
        self.assertEqual(tracks.count("poser"), 1)
        prompt = oq_pipe.render_thin_solver_prompt("OT-900001", self.root / "work")
        self.assertLessEqual(len(prompt.splitlines()), 6)
        self.assertIn("check.py --public", prompt)


if __name__ == "__main__":
    unittest.main()

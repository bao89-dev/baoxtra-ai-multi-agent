import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from agency.team import evaluate, load, run_case, unique

ROOT = Path(__file__).resolve().parents[1] / "examples/team"


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.inputs = [load(ROOT / (name + ".json")) for name in ("request", "policy", "a", "b")]
        self.request, self.policy, self.a, self.b = self.inputs

    def execute(self):
        return evaluate(*self.inputs, evaluate(*self.inputs)["bundle_sha256"])

    def reject(self, reason):
        with patch("agency.team.run_case") as runner:
            with self.assertRaisesRegex(ValueError, reason):
                evaluate(*self.inputs, "0" * 64)
            runner.assert_not_called()

    def test_preflight_only(self):
        with patch("agency.team.run_case") as runner:
            result = evaluate(*self.inputs)
            runner.assert_not_called()
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertEqual(result["owners"]["features/status.py"]["role"], "Developer A")

    def test_integrated_pair(self):
        result = self.execute()
        self.assertEqual(result["status"], "LOCAL_PASS_UNTRUSTED")
        self.assertEqual(set(result["cases"]), {"API.1", "UI.1"})
        self.assertFalse(result["live_execution"] or result["auto_merge"] or result["dispatch"])
        self.assertEqual(result["release_gate"], "HUMAN_APPROVAL_REQUIRED")

    def test_failure_is_localized(self):
        self.b["tasks"]["dev:UI"]["features/labels.py"] = "def label(value): return 'wrong'"
        result = self.execute()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["tasks"], {"dev:API": "LOCAL_PASS_UNTRUSTED", "dev:UI": "BLOCKED"})

    def test_conflict(self):
        self.policy["paths"]["dev:UI"] = ["features/status.py"]
        self.b["tasks"]["dev:UI"] = {"features/status.py": "pass"}
        self.reject("FILE_CONFLICT")

    def test_wrong_role(self):
        self.inputs[2:4] = self.b, self.a
        self.reject("WRONG_ROLE")

    def test_no_self_approval(self):
        self.a["approved"] = True
        self.reject("BUNDLE_MISMATCH")

    def test_cannot_supply_tests(self):
        self.b["tests"] = {}
        self.reject("BUNDLE_MISMATCH")

    def test_outside_scope(self):
        self.a["tasks"]["dev:API"]["features/other.py"] = "pass"
        self.reject("PATH_SCOPE")

    def test_protected_files(self):
        for path in ("../agency/pm.py", "tests/test_team.py", "features/__init__.py",
                     "features/../pm.py", ".github/workflows/ci.yml", "features/X.py"):
            self.policy["paths"]["dev:API"] = [path]
            self.a["tasks"]["dev:API"] = {path: "pass"}
            self.reject("UNSAFE_PATH")

    def test_plan_change(self):
        self.request["base_sha"] = "0" * 40
        self.reject("PLAN_MISMATCH")

    def test_unbound_bundle(self):
        self.b["plan_sha256"] = "0" * 64
        self.reject("BUNDLE_MISMATCH")

    def test_missing_criterion(self):
        self.policy["tests"].pop("API.1")
        self.reject("TEST_COVERAGE")

    def test_empty_test(self):
        self.policy["tests"]["UI.1"] = " "
        self.reject("EMPTY_TEST")

    def test_zero_collected(self):
        self.assertEqual(run_case({}, "import unittest")["status"], "FAILED")

    def test_skip_not_success(self):
        source = "import unittest\nclass T(unittest.TestCase):\n def test_x(self): self.skipTest('x')"
        self.assertEqual(run_case({}, source)["status"], "FAILED")

    def test_modified_after_review(self):
        approved = evaluate(*self.inputs)["bundle_sha256"]
        self.policy["tests"]["API.1"] += "# change"
        with self.assertRaisesRegex(ValueError, "REVIEW_MISMATCH"):
            evaluate(*self.inputs, approved)

    def test_timeout(self):
        with patch("agency.team.subprocess.run", side_effect=subprocess.TimeoutExpired("test", 10)):
            self.assertEqual(run_case({}, "pass")["status"], "TIMEOUT")

    def test_duplicate_keys(self):
        with self.assertRaisesRegex(ValueError, "DUPLICATE_KEY"):
            json.loads('{"tasks": {}, "tasks": {}}', object_pairs_hook=unique)

    def test_separate_workspaces(self):
        source = """import unittest
from pathlib import Path
class TestClean(unittest.TestCase):
    def test_clean(self):
        self.assertFalse(Path('marker').exists())
        Path('marker').touch()
"""
        for _ in range(2):
            self.assertEqual(run_case({}, source)["status"], "LOCAL_PASS_UNTRUSTED")

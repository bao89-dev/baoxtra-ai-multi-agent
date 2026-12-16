import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from agency.fast_gate import container, gate, scan
from agency.team import load

ROOT = Path(__file__).resolve().parents[1] / "examples/team"


class FastGateTests(unittest.TestCase):
    def setUp(self):
        self.inputs = [load(ROOT / (k + ".json")) for k in ("request", "policy", "a", "b")]
        self.sha = gate(self.inputs)["bundle_sha256"]

    def test_preflight(self):
        with patch("agency.fast_gate.sandbox") as runner:
            self.assertEqual(gate(self.inputs)["status"], "NEEDS_REVIEW")
            runner.assert_not_called()

    def test_explicit_digest(self):
        with patch("agency.fast_gate.sandbox") as runner:
            self.assertEqual(gate(self.inputs, "wrong")["reason"], "REVIEW_MISMATCH")
            runner.assert_not_called()

    def test_syntax(self):
        for code in ("def bad(", "return 3"):
            self.assertIn("SYNTAX", scan(code))

    def test_secret_redaction(self):
        secret = "fixture_" + "x" * 24
        self.inputs[1]["tests"]["API.1"] = f"password = '{secret}'"
        result = gate(self.inputs)
        self.assertEqual(result["issues"]["test:API.1"], ["SECRET_PATTERN"])
        self.assertNotIn(secret, json.dumps(result))

    def test_static_rejection_before_execution(self):
        self.inputs[2]["tasks"]["dev:API"]["features/status.py"] = "import requests"
        with patch("agency.fast_gate.sandbox") as runner:
            self.assertEqual(gate(self.inputs, self.sha)["reason"], "STATIC_REJECTED")
            runner.assert_not_called()

    def test_dynamic_code(self):
        self.assertIn("DYNAMIC_CODE", scan("eval('1')"))

    def test_relative_import(self):
        self.assertIn("IMPORT_POLICY", scan("from . import helper"))

    def test_disallowed_dependency(self):
        self.assertIn("IMPORT_POLICY", scan("from unknown_package import api"))

    def test_missing_docker(self):
        with patch("agency.fast_gate.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(gate(self.inputs, self.sha)["reason"], "SANDBOX_UNAVAILABLE")

    def test_size_limit(self):
        self.inputs[1]["tests"]["UI.1"] = "x" * 200001
        self.assertEqual(gate(self.inputs)["reason"], "SIZE_LIMIT")

    def test_overlapping_roles(self):
        self.inputs[3] = self.inputs[2]
        self.assertEqual(gate(self.inputs)["status"], "BLOCKED")

    def test_no_host_fallback(self):
        with patch("agency.fast_gate.sandbox", return_value=False):
            self.assertEqual(gate(self.inputs, self.sha)["status"], "BLOCKED")

    def test_success_cannot_release(self):
        with patch("agency.fast_gate.sandbox", return_value=True):
            result = gate(self.inputs, self.sha)
        self.assertEqual(result["status"], "LOCAL_PASS_UNTRUSTED")
        self.assertFalse(result["dispatch"] or result["live_execution"] or result["auto_merge"])

    def test_container_options(self):
        with patch("agency.fast_gate.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(container(ROOT, "image", "tests"), "NO_TEST_RECEIPT")
        args = run.call_args.args[0]
        for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--user=65534:65534",
                     "--security-opt=no-new-privileges", "--pids-limit=64", "--pull=never"):
            self.assertIn(flag, args)

    def test_timeout_cleanup(self):
        with patch("agency.fast_gate.subprocess.run",
                   side_effect=[subprocess.TimeoutExpired("docker", 45), None]) as run:
            self.assertEqual(container(ROOT, "image", "tests"), "TIMEOUT")
            self.assertEqual(run.call_args.args[0][:3], ["docker", "rm", "-f"])

    def test_early_lint_stop(self):
        with patch("agency.fast_gate.subprocess.run") as inspect, patch(
                "agency.fast_gate.container", return_value="FAILED") as run:
            inspect.return_value.stdout = "sha256:" + "a" * 64
            report = gate(self.inputs, self.sha)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(report["checks"]["lint"], "FAILED")
        self.assertNotIn("tests", report["checks"])

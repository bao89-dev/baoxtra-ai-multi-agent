"""Synthetic transport only. Real CI and Docker are checked after the push."""
import base64
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from agency import e2e
from agency.pm import plan
from agency.team import prepare
from test_github_provenance import fixtures, SHA, RUN_ID

FAST = 76543


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "out"
        self.args = e2e.inputs()
        self.ci = fixtures()
        self.run = dict(self.ci["runs/"], id=FAST, workflow_id=456777374,
                        path=".github/workflows/fast-gate.yml")
        self.jobs = []
        for name, steps in [("bundle-check", ["Run reviewed fixture in restricted containers",
                                              "Check blocking behavior in real containers"]),
                            ("dependency-audit", ["Audit resolved Control API dependencies"])]:
            self.jobs.append(dict(self.ci["jobs"]["jobs"][0], name=name, run_id=FAST,
                                  id=51 + len(self.jobs), steps=[
                                      dict(name=k, conclusion="success") for k in steps]))
        self.report = dict(e2e.gate(self.args), status="LOCAL_PASS_UNTRUSTED", checks={
            "image": "sha256:" + "f" * 64, "lint": "OK", "types": "OK", "static": "OK",
            "tests": {"API.1": "OK", "UI.1": "OK"}})
        self.deps = [{"name": "sample", "version": "1", "vulns": []}]
        self.archives = {}

    def fetch(self, path):
        if "/contents/" in path:
            file = Path(__file__).resolve().parents[1] / self.run["path"]
            return ({"content": base64.b64encode(file.read_bytes()).decode()}
                    if "fast-gate.yml" in path else self.ci["workflow"])
        if f"/runs/{FAST}" not in path:
            if path.endswith("/zip"):
                n = int(path.split("/")[-2])
                return self.ci["zip"] if n == 44 else self.archives[n]
            if path.endswith(str(RUN_ID)):
                return self.ci["runs/"]
            return self.ci[path.split("?")[0].split("/")[-1]]
        if "/jobs?" in path:
            return dict(total_count=2, jobs=self.jobs)
        if "/artifacts?" not in path:
            return self.run
        artifacts = []
        for n, name, member, value in [
                (55, "fast-gate-report", "fast-gate.json", self.report),
                (56, "dependency-audit", "dependency-audit.json", {"dependencies": self.deps})]:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr(member, json.dumps(value))
            data = self.archives[n] = buf.getvalue()
            artifacts.append(dict(id=n, name=name, expired=False, size_in_bytes=len(data),
                                  digest="sha256:" + hashlib.sha256(data).hexdigest(),
                                  workflow_run=dict(head_sha=SHA, id=FAST)))
        return dict(total_count=2, artifacts=artifacts)

    def execute(self):
        with patch.object(e2e.gh, "github_get", self.fetch):
            return e2e.review(SHA, RUN_ID, FAST, self.out)

    def blocked(self):
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.assertFalse(self.out.exists())

    def test_01_pm(self):
        contract = plan(self.args[0])["contract"]
        self.assertIn(["dev:API", "dev:UI"], contract["waves"])
        self.assertLess(contract["waves"].index(["ci"]), contract["waves"].index(["verify"]))

    def test_02_parallel_inputs(self):
        receipt, _, _ = prepare(*self.args)
        self.assertEqual({v["role"] for v in receipt["owners"].values()},
                         {"Developer A", "Developer B"})
        self.assertEqual(receipt["bundle_sha256"], e2e.PIN)

    def test_03_conflict(self):
        path = "features/status.py"
        self.args[1]["paths"]["dev:UI"] = [path]
        self.args[3]["tasks"]["dev:UI"] = {path: "pass"}
        with self.assertRaisesRegex(ValueError, "FILE_CONFLICT"):
            prepare(*self.args)

    def test_04_docker_contract(self):
        for key in ("lint", "types", "tests"):
            with patch.dict(self.report["checks"], {key: "FAILED"}):
                self.blocked()
        self.deps[0]["vulns"] = [{"id": "sample"}]
        self.blocked()

    def test_05_tester_policy(self):
        self.args[2]["tests"] = {}
        self.assertEqual(e2e.gate(self.args)["status"], "BLOCKED")

    def test_06_hash(self):
        self.ci["zip"] += b"!"
        self.blocked()

    def test_07_ci_failure(self):
        self.ci["jobs"]["jobs"][0]["conclusion"] = "failure"
        self.blocked()

    def test_08_wrong_commit(self):
        self.run["head_sha"] = "b" * 40
        self.blocked()
        self.run["head_sha"] = SHA
        self.ci["runs/"]["head_sha"] = "c" * 40
        self.blocked()

    def test_09_limits(self):
        for key in ("spent_cents", "retries_used"):
            with patch.dict(self.args[0]["limits"], {key: 100}):
                self.assertEqual(plan(self.args[0])["status"], "BLOCKED")

    def test_10_no_release(self):
        for flag in ("auto_merge", "live_execution", "dispatch"):
            with patch.dict(self.report, {flag: True}):
                self.blocked()

    def test_11_receipts(self):
        self.assertEqual(self.execute()["status"], "REVIEW_REQUIRED")
        e, h = [e2e.load(self.out / (k + "-v1.json")) for k in ("evidence", "handoff")]
        e2e.ci_review.validate_pair(e, h, e2e.TASK, SHA, RUN_ID)
        h["evidence_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            e2e.ci_review.validate_pair(e, h, e2e.TASK, SHA, RUN_ID)

    def test_12_pipeline(self):
        record = self.execute()
        self.assertEqual(record, e2e.load(self.out / "review.json"))
        self.assertEqual(record["status"], "REVIEW_REQUIRED")
        self.assertEqual(record["release_gate"], "HUMAN_APPROVAL_REQUIRED")
        self.assertFalse(record["auto_merge"] or record["live_execution"] or record["dispatch"])
        self.assertEqual(self.execute()["status"], "BLOCKED")

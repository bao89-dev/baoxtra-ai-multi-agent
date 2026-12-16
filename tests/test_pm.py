import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agency.pm import plan

ROOT = Path(__file__).resolve().parents[1]


class TestPM(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "examples/pm_vi.json").read_text(encoding="utf8"))
        self.features = self.data["features"]
        self.limits = self.data["limits"]

    def blocked(self):
        result = plan(self.data)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertFalse(result["dispatch"] or result["auto_merge"] or result["live_execution"])
        self.assertNotIn("contract", result)

    def test_vietnamese_review_only(self):
        result = plan(self.data)
        self.assertEqual(result["status"], "NEEDS_HUMAN_APPROVAL")
        self.assertIn("Thế Bảo", result["summary"])
        self.assertFalse(result["dispatch"] or result["auto_merge"] or result["live_execution"])

    def test_parallel_then_join(self):
        waves = plan(self.data)["contract"]["waves"]
        self.assertIn(["dev:API", "dev:UI"], waves)
        self.assertLess(waves.index(["dev:API", "dev:UI"]), waves.index(["dev:LINK"]))

    def test_topology_and_owners(self):
        contract = plan(self.data)["contract"]
        tasks = {t["id"]: t for t in contract["tasks"]}
        done = set()
        for wave in contract["waves"]:
            self.assertEqual(len({tasks[k]["role"] for k in wave}), len(wave))
            for key in wave:
                self.assertTrue(set(tasks[key]["depends_on"]) <= done)
            done.update(wave)
        self.assertEqual(done, set(tasks))
        for key in ("tests", "test-run", "security", "verify"):
            self.assertEqual(set(tasks[key]["criteria_ids"]), set(contract["criteria"]))
        self.assertEqual(contract["waves"][-1], ["review"])

    def test_fingerprint(self):
        result = plan(self.data)
        raw = json.dumps(result["contract"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self.assertEqual(hashlib.sha256(raw.encode()).hexdigest(), result["plan_sha256"])
        self.assertEqual(result, plan(self.data))
        self.features[0]["criteria"].append("Không bỏ sót log.")
        self.assertNotEqual(result["plan_sha256"], plan(self.data)["plan_sha256"])

    def test_cycle(self):
        self.features[0]["depends_on"] = ["LINK"]
        self.blocked()

    def test_unknown_dependency(self):
        self.features[1]["depends_on"] = ["absent"]
        self.blocked()

    def test_duplicate_feature(self):
        self.features.append(self.features[0])
        self.blocked()

    def test_no_criteria(self):
        self.features[0]["criteria"] = []
        self.blocked()

    def test_reject_live(self):
        self.data["mode"] = "LIVE"
        self.blocked()

    def test_reject_injected_approval(self):
        self.data["approved"] = True
        self.blocked()

    def test_budget_boundary(self):
        self.limits["budget_cents"] = 45
        self.assertEqual(plan(self.data)["contract"]["budget"]["projected_cents"], 40)
        self.limits["budget_cents"] = 44
        self.blocked()

    def test_retry_boundary(self):
        self.limits["retries_used"] = 3
        self.assertEqual(plan(self.data)["contract"]["budget"]["retries_after_current"], 0)
        self.limits["retries_used"] = 4
        self.blocked()

    def test_retry_cap(self):
        self.limits.update(max_retries=6, round_cents=0)
        self.blocked()

    def test_invalid_cost(self):
        for value in (-1, True, 1.2, "0", None):
            self.limits["round_cents"] = value
            self.blocked()

    def test_risk(self):
        self.data["risk_flags"] = ["financial", "credentials", "external_data"]
        contract = plan(self.data)["contract"]
        self.assertEqual(contract["risk_score"], 10)
        self.assertEqual(len(contract["controls"]), 3)

    def test_unknown_risk(self):
        self.data["risk_flags"] = ["unknown"]
        self.blocked()

    def test_invalid_sha(self):
        self.data["base_sha"] = "main"
        self.blocked()

    def test_cli_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "in.json", Path(tmp) / "out.json"
            src.write_text("{")
            cmd = [sys.executable, "-m", "agency.cli", "pm-plan", "--input", str(src), "--output", str(dst)]
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(dst.read_text())["status"], "BLOCKED")

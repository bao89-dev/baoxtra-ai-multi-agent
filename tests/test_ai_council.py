import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agency import ai_council as council
from agency.ai_council import api

ROOT = Path(__file__).resolve().parents[1] / "examples"


def reply(name, decision="OK"):
    text = json.dumps({"vote": decision, "note": "Kiểm tra lại."})
    if name == "gemini":
        return dict(candidates=[dict(finishReason="STOP", content=dict(parts=[dict(text=text)]))],
                    usageMetadata=dict(promptTokenCount=100, totalTokenCount=120))
    if name == "claude":
        return dict(stop_reason="end_turn", content=[dict(type="text", text=text)],
                    usage=dict(input_tokens=100, output_tokens=20))
    return dict(choices=[dict(finish_reason="stop", message=dict(content=text))],
                usage=dict(prompt_tokens=100, completion_tokens=20, total_tokens=120))


class Council(unittest.TestCase):
    def setUp(self):
        self.req = council.load(ROOT / "team/request.json")
        self.policy = council.load(ROOT / "council/demo.json")
        for member in self.policy["members"].values():
            member["model"] = "test-model"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger.db"
        env = {item[1]: "test-only" for item in api.SERVICES.values()}
        self.enterContext(patch.dict(os.environ, dict(env, BX_ENABLE_COUNCIL="YES")))
        self.send = self.enterContext(patch.object(api, "send", side_effect=lambda name, *a: reply(name)))

    def preview(self):
        return council.review(self.req, self.policy)

    def execute(self):
        return council.review(self.req, self.policy, approved=self.preview()["fingerprint"], db_path=self.db)

    def test_preview_private(self):
        r = self.preview()
        self.assertEqual(r["reserved_ceiling_micro"], 20480)
        self.assertNotIn(self.req["owner"], json.dumps(r["prompts"], ensure_ascii=False))
        self.assertFalse(self.db.exists())
        self.send.assert_not_called()

    def test_disarmed(self):
        os.environ.pop("BX_ENABLE_COUNCIL")
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.send.assert_not_called()

    def test_missing_key(self):
        os.environ.pop("DEEPSEEK_API_KEY")
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.send.assert_not_called()

    def test_demo_cannot_spend(self):
        self.policy = council.load(ROOT / "council/demo.json")
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.send.assert_not_called()

    def test_changed_policy(self):
        key = self.preview()["fingerprint"]
        self.policy["members"]["gpt"]["input_nano"] += 1
        self.assertEqual(council.review(self.req, self.policy, approved=key,
                                        db_path=self.db)["status"], "BLOCKED")
        self.send.assert_not_called()

    def test_no_quorum_bypass(self):
        self.policy["members"].pop("gpt")
        self.assertEqual(self.preview()["status"], "BLOCKED")

    def test_provider_payloads(self):
        for name in api.SERVICES:
            path, data = api.payload(name, "model", "test", 256)
            self.assertIn(256, data.get("generationConfig", data).values())
            self.assertTrue(path.startswith("/"))
            with self.assertRaises(ValueError):
                api.payload(name, "../bad", "test", 256)

    def test_bad_price(self):
        for value in (-1, 0, True, 1.2, "2"):
            self.policy["members"]["claude"]["output_nano"] = value
            self.assertEqual(self.preview()["status"], "BLOCKED")

    def test_cap(self):
        self.policy["round_micro"] = 20479
        self.assertEqual(self.preview()["status"], "BLOCKED")
        self.policy["round_micro"] = 20480
        self.req["limits"]["round_cents"] = 1
        self.assertEqual(self.preview()["status"], "BLOCKED")

    def test_advisory_only(self):
        r = self.execute()
        self.assertEqual(r["status"], "REVIEW_REQUIRED")
        self.assertEqual(r["estimated_micro"], 560)
        self.assertEqual(len(r["members"]), 4)
        self.assertFalse(r["live_execution"] or r["auto_merge"] or r["dispatch"])
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.assertEqual(self.send.call_count, 4)

    def test_day_limit(self):
        self.policy["day_micro"] = 20480
        self.execute()
        self.policy["id"] = "second"
        self.assertEqual(self.execute()["stage"], "RESERVATION")
        self.assertEqual(self.send.call_count, 4)

    def test_concurrent(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.execute()["status"], range(2)))
        self.assertCountEqual(results, ["BLOCKED", "REVIEW_REQUIRED"])
        self.assertEqual(self.send.call_count, 4)

    def test_veto(self):
        self.send.side_effect = lambda name, *a: reply(name, "BLOCK")
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.assertEqual(self.send.call_count, 1)

    def test_disagreement(self):
        self.send.side_effect = lambda name, *a: reply(name, "REVISE" if name == "claude" else "OK")
        self.assertEqual(self.execute()["status"], "REVISION_REQUIRED")

    def test_timeout_holds_credit(self):
        self.send.side_effect = TimeoutError("never expose secret")
        r = self.execute()
        self.assertNotIn("secret", str(r))
        self.assertEqual(r["held_micro"], 20480)
        self.policy["id"] = "another"
        self.assertEqual(self.execute()["stage"], "RESERVATION")
        self.assertEqual(self.send.call_count, 1)

    def test_missing_usage(self):
        self.send.side_effect = lambda *args: {}
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.assertEqual(self.send.call_count, 1)

    def test_overrun(self):
        data = reply("gpt")
        data["usage"].update(completion_tokens=900, total_tokens=1000)
        self.send.side_effect = lambda *args: data
        self.assertEqual(self.execute()["status"], "BLOCKED")
        self.assertEqual(self.send.call_count, 1)

    def test_extra_action(self):
        data = reply("gpt")
        data["choices"][0]["message"]["content"] = '{"vote":"OK","note":"ok","merge":true}'
        with self.assertRaises(ValueError):
            api.parse("gpt", data)

    def test_invalid_plan(self):
        self.req["mode"] = "LIVE"
        self.assertEqual(self.preview()["status"], "BLOCKED")
        self.send.assert_not_called()


class Transport(unittest.TestCase):
    def test_four_envelopes_offline(self):
        for name, (host, env, _) in api.SERVICES.items():
            with self.subTest(name=name), patch.dict(os.environ, {env: "synthetic-key"}), \
                    patch.object(api.http.client, "HTTPSConnection") as connect:
                conn = connect.return_value
                response = conn.getresponse.return_value
                response.status = 200
                response.read.return_value = json.dumps(reply(name)).encode()
                self.assertEqual(api.parse(name, api.send(name, "test", "data", 256))[1:], (100, 20))
                connect.assert_called_once_with(host, timeout=30)
                method, path, body, headers = conn.request.call_args.args
                self.assertEqual(method, "POST")
                self.assertNotIn("synthetic-key", path + body.decode())
                self.assertIn("synthetic-key", str(headers))
                conn.close.assert_called_once()

    def test_redirect_and_rate_limit_no_retry(self):
        for status in (302, 429, 500):
            with patch.dict(os.environ, {"OPENAI_API_KEY": "synthetic-key"}), \
                    patch.object(api.http.client, "HTTPSConnection") as connect:
                conn = connect.return_value
                conn.getresponse.return_value.status = status
                with self.assertRaises(ValueError):
                    api.send("gpt", "test", "data", 256)
                self.assertEqual(conn.request.call_count, 1)
                conn.close.assert_called_once()

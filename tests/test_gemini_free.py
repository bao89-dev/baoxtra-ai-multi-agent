import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agency import gemini_free as gf


def response(vote="OK", total=60):
    text = json.dumps(dict(vote=vote, note="Test missing log"))
    return dict(candidates=[dict(finishReason="STOP", content=dict(parts=[dict(text=text)]))],
                usageMetadata=dict(promptTokenCount=40, totalTokenCount=total))


class GeminiFree(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("builtins.print"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(patch.object(gf, "HOME", self.home))
        self.http = self.enterContext(patch.object(gf.api.http.client, "HTTPSConnection"))
        self.conn = self.http.return_value
        self.res = self.conn.getresponse.return_value
        self.res.status = 200
        self.res.read.return_value = json.dumps(response()).encode()
        self.info = gf.preview(gf.example())

    def attempt(self, **overrides):
        args = dict(confirmed=True, key="dummy-key", fingerprint=self.info["fingerprint"])
        return gf.run(**dict(args, **overrides))

    def test_preview_minimal(self):
        self.assertEqual(self.info["tester_ids"], ["API.1", "UI.1"])
        for value in ("Thế Bảo", "import unittest", "def status", "bao89-dev"):
            self.assertNotIn(value, self.info["prompt"])
        self.http.assert_not_called()

    def test_modified_developer_input(self):
        bundle = gf.example()
        bundle[2]["tasks"]["dev:API"]["features/status.py"] += "\n"
        with self.assertRaises(ValueError):
            gf.preview(bundle)

    def test_missing_test(self):
        bundle = gf.example()
        bundle[1]["tests"].pop("UI.1")
        with self.assertRaises(ValueError):
            gf.preview(bundle)

    def test_unsigned(self):
        for options in (dict(confirmed=False), dict(key=""), dict(fingerprint="different")):
            self.assertEqual(self.attempt(**options)["calls"], 0)
        self.http.assert_not_called()

    def test_one_provider(self):
        with patch.dict("os.environ", {}, clear=True):
            r = self.attempt()
        self.assertEqual(r["status"], "ADVISORY_ONLY")
        self.assertEqual(r["total_tokens"], 60)
        self.assertFalse(r["auto_merge"] or r["dispatch"] or r["live_execution"] or r["council_approved"])
        self.http.assert_called_once_with("generativelanguage.googleapis.com", timeout=30)
        method, path, body, headers = self.conn.request.call_args.args
        self.assertEqual(headers["x-goog-api-key"], "dummy-key")
        self.assertNotIn("dummy-key", path + body.decode() + json.dumps(r))
        self.assertEqual(json.loads(body)["generationConfig"]["maxOutputTokens"], 512)
        self.assertEqual(json.loads(next(self.home.glob("*.json")).read_text()), r)

    def test_veto(self):
        self.res.read.return_value = json.dumps(response("BLOCK")).encode()
        self.assertEqual(self.attempt()["reason"], "MODEL_VETO")

    def test_revision(self):
        self.res.read.return_value = json.dumps(response("REVISE")).encode()
        self.assertEqual(self.attempt()["status"], "REVISION_REQUIRED")

    def test_429_stop(self):
        self.res.status = 429
        self.assertEqual(self.attempt()["reason"], "QUOTA_OR_RATE_LIMIT")
        self.assertEqual(self.attempt()["reason"], "LOCAL_DAY_LIMIT")
        self.conn.request.assert_called_once()

    def test_auth_error(self):
        self.res.status = 403
        self.assertEqual(self.attempt()["status"], "BLOCKED")
        self.conn.request.assert_called_once()

    def test_timeout_no_retry(self):
        self.conn.getresponse.side_effect = TimeoutError("dummy-key")
        r = self.attempt()
        self.assertNotIn("dummy-key", str(r))
        self.assertEqual(r["status"], "BLOCKED")
        self.assertEqual(self.attempt()["calls"], 0)

    def test_concurrent(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.attempt()["calls"], range(2)))
        self.assertEqual(sorted(results), [0, 1])
        self.conn.request.assert_called_once()

    def test_overspend(self):
        self.res.read.return_value = json.dumps(response(total=800)).encode()
        self.assertEqual(self.attempt()["reason"], "TOKEN_LIMIT")

    def test_usage_required(self):
        data = response()
        del data["usageMetadata"]
        self.res.read.return_value = json.dumps(data).encode()
        self.assertEqual(self.attempt()["reason"], "INVALID_REPLY")

    def test_lowercase_free(self):
        with patch("builtins.input", return_value=" free "), patch("getpass.getpass", return_value="demo"):
            self.assertEqual(gf.interactive()["status"], "ADVISORY_ONLY")

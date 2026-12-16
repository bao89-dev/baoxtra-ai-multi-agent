import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from jsonschema import ValidationError

from agency.ci_review import REPO, append, review, validate_pair

SHA = "a" * 40
RUN = 123
TASK = "BX-MA-002"


class TestReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger.db"
        self.out = Path(tmp.name) / "receipt"
        mock = patch("agency.ci_review.verify_ci_metadata")
        self.verify = mock.start()
        self.addCleanup(mock.stop)
        self.verify.return_value = dict(
            repo=REPO, commit_sha=SHA, run_id=RUN, run_attempt=1,
            status="CI_METADATA_VERIFIED", verification_level="CI_METADATA_AND_LOG_DIGEST",
            run_url=f"https://github.com/{REPO}/actions/runs/{RUN}",
            job_ids={"unit-tests": 1, "frontend": 2}, artifact_id=3,
            artifact_sha256="b" * 64, log_sha256="c" * 64)

    def issue(self):
        return review(TASK, SHA, RUN, self.db, self.out)

    def pair(self):
        self.issue()
        return [json.loads((self.out / f"{name}-v1.json").read_bytes())
                for name in ("evidence", "handoff")]

    def reject(self, e, h):
        with self.assertRaises((ValidationError, ValueError)):
            validate_pair(e, h, TASK, SHA, RUN)

    def test_review_only(self):
        e, h = self.pair()
        self.verify.assert_called_once_with(REPO, SHA, RUN)
        self.assertFalse(h["auto_merge"] or h["live_execution"])
        self.assertEqual(h["verifier_status"], "REVIEW_REQUIRED")
        validate_pair(e, h, TASK, SHA, RUN)

    def test_block_recorded_without_handoff(self):
        self.verify.return_value = dict(status="BLOCKED", reasons=["offline"])
        self.assertEqual(self.issue()["status"], "BLOCKED")
        self.assertFalse(self.out.exists())
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertIn("offline", conn.execute("SELECT payload FROM ledger").fetchone()[0])

    def test_missing_fields(self):
        e, h = self.pair()
        for record in (e, h):
            for key in list(record):
                value = record.pop(key)
                self.reject(e, h)
                record[key] = value

    def test_bad_exit(self):
        e, h = self.pair()
        self.reject(dict(e, exit_code=1), h)

    def test_task_swap(self):
        e, h = self.pair()
        self.reject(e, dict(h, task_id="other"))

    def test_sha_swap(self):
        e, h = self.pair()
        self.reject(e, dict(h, commit_sha="d" * 40))

    def test_log_change(self):
        e, h = self.pair()
        self.reject(dict(e, log_sha256="d" * 64), h)

    def test_handoff_without_evidence(self):
        self.reject(None, self.pair()[1])

    def test_release_flag(self):
        e, h = self.pair()
        self.reject(e, dict(h, auto_merge=True))

    def test_untrusted_source(self):
        e, h = self.pair()
        self.reject(dict(e, provenance="LOCAL_UNTRUSTED"), h)

    def test_wrong_verifier_run(self):
        self.verify.return_value["run_id"] += 1
        with self.assertRaises(ValueError):
            self.issue()
        self.assertFalse(self.out.exists())

    def test_metadata_only(self):
        self.verify.return_value["verification_level"] = "CI_METADATA_ONLY"
        with self.assertRaises(ValueError):
            self.issue()

    def test_no_overwrite(self):
        self.issue()
        with self.assertRaises(FileExistsError):
            self.issue()

    def test_ledger_tamper(self):
        append(self.db, {"status": "BLOCKED"})
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE ledger SET payload='changed'")
        with self.assertRaises(ValueError):
            self.issue()
        self.assertFalse((self.out / "handoff-v1.json").exists())

    def test_truncation_with_checkpoint(self):
        tip = append(self.db, {"status": "BLOCKED"})
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("DELETE FROM ledger")
        with self.assertRaises(ValueError):
            append(self.db, {}, tip)

    def test_parallel_writers(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            tips = list(pool.map(lambda i: append(self.db, {"id": i}), range(8)))
        self.assertEqual(len(set(tips)), 8)
        append(self.db, {"id": 9})

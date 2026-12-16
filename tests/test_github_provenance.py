import base64
import hashlib
import io
from pathlib import Path
import unittest
import zipfile
from agency.github_provenance import verify_ci_metadata

REPO = "bao89-dev/baoxtra-ai-multi-agent"
SHA = "a" * 40
RUN_ID = 12345
LOG = b"Ran 66 tests in 0.581s\n\nOK\n"


def fixtures(log=LOG):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("test-output.txt", log)
    data = stream.getvalue()
    jobs = []
    for name, steps in (("unit-tests", ["Unit tests", "Upload CI log"]),
                        ("frontend", ["Frontend contract tests", "Next.js build"])):
        jobs.append(dict(name=name, id=10 + len(jobs), run_id=RUN_ID, run_attempt=1,
                         head_sha=SHA, conclusion="success", status="completed",
                         steps=[dict(name=s, conclusion="success", status="completed") for s in steps]))
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
    return {
        "workflow": {"content": base64.b64encode(workflow.read_text(encoding="utf8").encode()).decode()},
        "runs/": dict(id=RUN_ID, head_sha=SHA, repository=dict(full_name=REPO, id=1441414962),
                      head_repository=dict(id=1441414962), workflow_id=407700992, run_attempt=1,
                      path=".github/workflows/ci.yml", status="completed", conclusion="success", event="push"),
        "jobs": dict(total_count=2, jobs=jobs),
        "artifacts": dict(total_count=1, artifacts=[dict(
            id=44, name="unit-test-log", expired=False, size_in_bytes=len(data),
            digest="sha256:" + hashlib.sha256(data).hexdigest(),
            workflow_run=dict(id=RUN_ID, head_sha=SHA))]),
        "zip": data,
    }


def check(data=None, sha=SHA, run_id=RUN_ID, repo=REPO):
    data = data or fixtures()

    def fake_fetch(path):
        if "/contents/" in path:
            return data["workflow"]
        if path.endswith("/runs/" + str(RUN_ID)):
            return data["runs/"]
        return data[path.split("?")[0].split("/")[-1]]

    return verify_ci_metadata(repo, sha, run_id, fetcher=fake_fetch)


class TestGitHubProvenance(unittest.TestCase):
    def test_success_metadata_only(self):
        result = check()
        self.assertEqual(result["status"], "CI_METADATA_VERIFIED")
        self.assertEqual(result["artifact_id"], 44)
        self.assertEqual(result["release_gate"], "HUMAN_APPROVAL_REQUIRED")
        self.assertFalse(result["live_execution"])
        self.assertFalse(result["auto_merge"])

    def test_invalid_repo(self):
        self.assertEqual(check(repo="../etc/passwd")["status"], "BLOCKED")

    def test_invalid_sha(self):
        self.assertEqual(check(sha="short")["status"], "BLOCKED")

    def test_invalid_run_id(self):
        self.assertEqual(check(run_id=True)["status"], "BLOCKED")

    def test_wrong_commit(self):
        data = fixtures(); data["runs/"]["head_sha"] = "b" * 40
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_wrong_repository(self):
        data = fixtures(); data["runs/"]["repository"]["full_name"] = "other/repo"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_failed_workflow(self):
        data = fixtures(); data["runs/"]["conclusion"] = "failure"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_pending_workflow(self):
        data = fixtures(); data["runs/"]["status"] = "in_progress"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_wrong_workflow(self):
        data = fixtures(); data["runs/"]["path"] = ".github/workflows/untrusted.yml"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_failed_job(self):
        data = fixtures(); data["jobs"]["jobs"][0]["conclusion"] = "failure"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_missing_upload_step(self):
        data = fixtures(); data["jobs"]["jobs"][0]["steps"].pop()
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_expired_artifact(self):
        data = fixtures(); data["artifacts"]["artifacts"][0]["expired"] = True
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_wrong_artifact_commit(self):
        data = fixtures(); data["artifacts"]["artifacts"][0]["workflow_run"]["head_sha"] = "b" * 40
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_paginated_jobs_are_not_trusted(self):
        data = fixtures(); data["jobs"]["total_count"] = 101
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_paginated_artifacts_are_not_trusted(self):
        data = fixtures(); data["artifacts"]["total_count"] = 101
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_network_failure_fails_closed(self):
        def boom(path): raise OSError("offline")
        self.assertEqual(verify_ci_metadata(REPO, SHA, RUN_ID, fetcher=boom)["status"], "BLOCKED")

    def test_reversed_jobs_and_log_hash(self):
        data = fixtures()
        data["jobs"]["jobs"].reverse()
        self.assertEqual(check(data)["log_sha256"], hashlib.sha256(LOG).hexdigest())

    def test_missing_frontend(self):
        data = fixtures()
        data["jobs"]["jobs"].pop()
        data["jobs"]["total_count"] = 1
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_duplicate_job(self):
        data = fixtures()
        data["jobs"]["jobs"][1]["name"] = "unit-tests"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_failed_frontend(self):
        data = fixtures()
        data["jobs"]["jobs"][1]["conclusion"] = "failure"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_missing_build(self):
        data = fixtures()
        data["jobs"]["jobs"][1]["steps"].pop()
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_wrong_job_sha(self):
        data = fixtures()
        data["jobs"]["jobs"][1]["head_sha"] = "b" * 40
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_stale_attempt(self):
        data = fixtures()
        data["jobs"]["jobs"][0]["run_attempt"] = 2
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_changed_workflow(self):
        data = fixtures()
        data["workflow"]["content"] = "YWJj"
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_missing_artifact(self):
        data = fixtures()
        data["artifacts"] = dict(total_count=0, artifacts=[])
        self.assertEqual(check(data)["status"], "BLOCKED")

    def test_changed_zip_byte(self):
        data = fixtures()
        data["zip"] = b"X" + data["zip"][1:]
        self.assertIn("Artifact digest or size mismatch", check(data)["reasons"])

    def test_zero_tests(self):
        self.assertEqual(check(fixtures(b"Ran 0 tests in 0.1s\n\nOK\n"))["status"], "BLOCKED")

    def test_failed_summary(self):
        self.assertEqual(check(fixtures(b"FAILED (failures=1)\n"))["status"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()

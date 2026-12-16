"""Read-only BX-MA-001 checks. Run this code from a trusted revision."""
import base64
import hashlib
import io
import json
import os
import re
import urllib.parse
import urllib.request
import zipfile

REPO = "bao89-dev/baoxtra-ai-multi-agent"
WORKFLOW = ".github/workflows/ci.yml"
# Reviewed ci.yml at e4a3704. Changes require an independent policy review.
WORKFLOW_SHA256 = "ec700ef56bdad4209e2ec74e54c245ba03bc533874365b186b4f8bd29cb327e2"
REQUIRED = {
    "unit-tests": ("Unit tests", "Upload CI log"),
    "frontend": ("Frontend contract tests", "Next.js build"),
}
LIMIT = 8 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read_url(url, token=None):
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.build_opener(NoRedirect).open(request, timeout=20) as response:
        data = response.read(LIMIT + 1)
        require(len(data) <= LIMIT, "Response too large")
        return data


def github_get(path):
    url = "https://api.github.com" + path
    try:
        data = read_url(url, os.getenv("GITHUB_TOKEN"))
    except urllib.error.HTTPError as error:
        if error.code != 302 or not path.endswith("/zip"):
            raise
        target = error.headers["Location"]
        parsed = urllib.parse.urlsplit(target)
        require(parsed.scheme == "https" and parsed.hostname and
                parsed.hostname.endswith((".blob.core.windows.net", ".actions.githubusercontent.com"))
                and not parsed.username and parsed.port in (None, 443), "Unexpected artifact host")
        return read_url(target)  # Never forward GitHub credentials.
    return data if path.endswith("/zip") else json.loads(data)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def positive(value):
    return type(value) is int and value > 0


def listing(response, key, count):
    items = response[key]
    require(type(response["total_count"]) is int and response["total_count"] == count
            and isinstance(items, list) and len(items) == count, "Incomplete or ambiguous " + key)
    return items


def check_jobs(response, run):
    seen = {}
    for job in listing(response, "jobs", len(REQUIRED)):
        name = job["name"]
        require(name in REQUIRED and name not in seen and positive(job["id"])
                and job["id"] not in seen.values(), "Unexpected or duplicate job")
        require(job["run_id"] == run["id"] and job["run_attempt"] == run["run_attempt"]
                and job["head_sha"] == run["head_sha"], "Job identity mismatch")
        require(job["status"] == "completed" and job["conclusion"] == "success", "Job failed")
        for step in REQUIRED[name]:
            matches = [s for s in job["steps"] if s["name"] == step]
            require(len(matches) == 1 and matches[0]["conclusion"] == "success"
                    and matches[0]["status"] == "completed", "Missing successful step: " + step)
        seen[name] = job["id"]
    return seen


def check_archive(data, artifact):
    digest = hashlib.sha256(data).hexdigest()
    require(len(data) == artifact["size_in_bytes"] and artifact["digest"] == "sha256:" + digest,
            "Artifact digest or size mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        require(archive.namelist() == ["test-output.txt"], "Unexpected ZIP contents")
        item = archive.infolist()[0]
        require(0 < item.file_size <= LIMIT and item.compress_type in
                (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "Invalid test log")
        log = archive.read(item)
    require(re.search(rb"(?m)^Ran [1-9][0-9]* tests? in [0-9.]+s\r?\n\r?\nOK\s*\Z", log),
            "Missing successful unittest summary")
    return {"artifact_sha256": digest, "log_sha256": hashlib.sha256(log).hexdigest()}


def verify_ci_metadata(repo, commit_sha, run_id, *, fetcher=None):
    """Check the GitHub record and downloaded bytes. No release authority."""
    result = dict(status="BLOCKED", verification_level="UNVERIFIED", repo=repo,
                  commit_sha=commit_sha, run_id=run_id, release_gate="HUMAN_APPROVAL_REQUIRED",
                  live_execution=False, auto_merge=False, reasons=[])
    fetch = fetcher or github_get
    try:
        require(repo == REPO and positive(run_id) and re.fullmatch("[0-9a-f]{40}", commit_sha),
                "Invalid repository, SHA or run ID")
        prefix = "/repos/" + repo
        path = f"{prefix}/actions/runs/{run_id}"
        run = fetch(path)
        require(run["id"] == run_id and run["head_sha"] == commit_sha
                and run["repository"]["full_name"] == repo and run["repository"]["id"] == 1441414962
                and run["head_repository"]["id"] == 1441414962, "Run identity mismatch")
        require(run["workflow_id"] == 407700992 and run["path"] == WORKFLOW
                and run["event"] in ("push", "workflow_dispatch"), "Require CI on an exact commit")
        require(run["status"] == "completed" and run["conclusion"] == "success"
                and run["run_attempt"] == 1, "Require successful first attempt")
        workflow = fetch(f"{prefix}/contents/{WORKFLOW}?ref={commit_sha}")
        raw = base64.b64decode("".join(workflow["content"].split()), validate=True)
        require(hashlib.sha256(raw).hexdigest() == WORKFLOW_SHA256, "Workflow content mismatch")
        jobs = check_jobs(fetch(path + "/jobs?per_page=100"), run)
        artifact, = listing(fetch(path + "/artifacts?per_page=100"), "artifacts", 1)
        ref = artifact["workflow_run"]
        require(artifact["name"] == "unit-test-log" and artifact["expired"] is False
                and positive(artifact["id"]) and positive(artifact["size_in_bytes"])
                and artifact["size_in_bytes"] <= LIMIT and ref["id"] == run_id
                and ref["head_sha"] == commit_sha, "Artifact identity or availability mismatch")
        data = fetch(f"{prefix}/actions/artifacts/{artifact['id']}/zip")
        hashes = check_archive(data, artifact)
        latest = fetch(path)
        require(latest == run or all(latest[k] == run[k] for k in
                ("id", "head_sha", "run_attempt", "status", "conclusion")), "Run changed")
        result.update(status="CI_METADATA_VERIFIED", verification_level="CI_METADATA_AND_LOG_DIGEST",
                      artifact_id=artifact["id"], job_ids=jobs, run_attempt=run["run_attempt"],
                      run_url=f"https://github.com/{repo}/actions/runs/{run_id}", **hashes)
    except Exception as error:
        # Never expose signed URLs, response bodies or credentials in diagnostics.
        result["reasons"].append(str(error) if type(error) is ValueError
                                 else "Verification failed: " + type(error).__name__)
    return result

"""Read-only V1.6 integration review. Run from an independently reviewed checkout."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import zipfile

from agency import ci_review, github_provenance as gh
from agency.fast_gate import gate
from agency.team import GUARDS, load, unique

TASK = "BX-MA-006"
ROOT = Path(__file__).resolve().parents[1] / "examples/team"
PIN = "bb572fdf572d0eb7d403a04ea3718723792a8f7cd78466dd4d198748888f6bc0"
WORKFLOW = "f8c073cad12827897c1677a520f24803dd6de9713175ad698f982438210148cd"
PREFIX = "/repos/" + gh.REPO


def inputs():
    request, policy = load(ROOT / "request.json"), load(ROOT / "policy.json")
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(load, [ROOT / "a.json", ROOT / "b.json"])
    return [request, policy, a, b]


def unpack(artifact, member, run):
    ref = artifact["workflow_run"]
    gh.require(artifact["expired"] is False and gh.positive(artifact["id"])
               and ref["head_sha"] == run["head_sha"] and ref["id"] == run["id"],
               "Artifact context mismatch")
    data = gh.github_get(f"{PREFIX}/actions/artifacts/{artifact['id']}/zip")
    gh.require(len(data) == artifact["size_in_bytes"] <= gh.LIMIT and
               artifact["digest"] == "sha256:" + hashlib.sha256(data).hexdigest(),
               "Archive mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        gh.require(archive.namelist() == [member] and
                   archive.getinfo(member).file_size <= gh.LIMIT, "Invalid archive")
        return json.loads(archive.read(member), object_pairs_hook=unique)


def check_fast(sha, fast_id):
    path = f"{PREFIX}/actions/runs/{fast_id}"
    run = gh.github_get(path)
    gh.require(run["repository"]["full_name"] == gh.REPO and
               run["repository"]["id"] == run["head_repository"]["id"] == 1441414962
               and run["workflow_id"] == 456777374 and run["event"] == "push"
               and run["id"] == fast_id and run["path"] == ".github/workflows/fast-gate.yml",
               "Unexpected Fast Gate")
    workflow = gh.github_get(f"{PREFIX}/contents/{run['path']}?ref={sha}")
    gh.require(hashlib.sha256(base64.b64decode(workflow["content"])).hexdigest() == WORKFLOW,
               "Fast Gate policy changed")
    jobs = gh.listing(gh.github_get(path + "/jobs?per_page=100"), "jobs", 2)
    required = {"bundle-check": ["Run reviewed fixture in restricted containers",
                                  "Check blocking behavior in real containers"],
                "dependency-audit": ["Audit resolved Control API dependencies"]}
    gh.require({j["name"] for j in jobs} == set(required) and
               len({j["id"] for j in jobs}) == 2, "Missing jobs")
    for record in [run, *jobs]:
        gh.require(record["head_sha"] == sha and record["run_attempt"] == 1
                   and record["status"] == "completed" and record["conclusion"] == "success",
                   "Unsuccessful or mismatched run")
    for job in jobs:
        gh.require(job["run_id"] == fast_id, "Wrong job")
        for step in required[job["name"]]:
            gh.require([s["conclusion"] for s in job["steps"] if s["name"] == step]
                       == ["success"], "Missing successful step")
    artifacts = gh.listing(gh.github_get(path + "/artifacts?per_page=100"), "artifacts", 2)
    by_name = {a["name"]: a for a in artifacts}
    report = unpack(by_name["fast-gate-report"], "fast-gate.json", run)
    audit = unpack(by_name["dependency-audit"], "dependency-audit.json", run)
    local = gate(inputs())
    gh.require(local["status"] == "NEEDS_REVIEW" and local["bundle_sha256"] == PIN
               and report["status"] == "LOCAL_PASS_UNTRUSTED"
               and all(report[k] == local[k] for k in
                       ("bundle_sha256", "policy_sha256", "plan_sha256", "base_sha", "owners"))
               and all(report[k] == v for k, v in GUARDS.items()), "Unreviewed bundle")
    checks = report["checks"]
    gh.require(checks["static"] == checks["lint"] == checks["types"] == "OK"
               and checks["tests"] == {"API.1": "OK", "UI.1": "OK"}
               and re.fullmatch("sha256:[0-9a-f]{64}", checks["image"]), "Incomplete Docker checks")
    deps = audit["dependencies"]
    gh.require(isinstance(deps, list) and deps and all(
        d["name"] and d["version"] and d["vulns"] == [] and "skip_reason" not in d for d in deps
    ), "Missing or vulnerable dependencies")
    latest = gh.github_get(path)
    gh.require(all(latest[k] == run[k] for k in
                   ("id", "head_sha", "run_attempt", "status", "conclusion")), "Run changed")
    return dict(run_id=fast_id, bundle=PIN, checks=checks, dependency_count=len(deps),
                archives={k: v["digest"] for k, v in by_name.items()})


def review(sha, ci, fast, output):
    stage = "context"
    try:
        gh.require(re.fullmatch("[0-9a-f]{40}", sha) and gh.positive(ci)
                   and gh.positive(fast) and ci != fast, "Invalid context")
        stage = "fast_gate"
        summary = check_fast(sha, fast)
        stage = "trusted_ci"
        target = Path(output)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            folder = Path(tmp) / "receipts"
            result = ci_review.review(TASK, sha, ci, Path(tmp) / "ledger.db", folder)
            gh.require(result["status"] == "REVIEW_REQUIRED", "CI blocked")
            stage = "handoff"
            evidence, handoff = [load(folder / (key + "-v1.json"))
                                 for key in ("evidence", "handoff")]
            ci_review.validate_pair(evidence, handoff, TASK, sha, ci)
            record = dict(**GUARDS, status="REVIEW_REQUIRED", task=TASK, commit=sha,
                          fast_gate=summary, ci=ci, evidence_sha256=ci_review.digest(evidence),
                          handoff_sha256=ci_review.digest(handoff), checkpoint=result["checkpoint"])
            (folder / "review.json").write_bytes(ci_review.encode(record))
            (Path(tmp) / "ledger.db").rename(folder / "ledger.db")
            gh.require(not target.exists(), "Output exists")
            folder.rename(target)
        return record
    except Exception as exc:
        return dict(**GUARDS, status="BLOCKED", stage=stage, error=type(exc).__name__)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sha", required=True)
    parser.add_argument("--ci", type=int, required=True)
    parser.add_argument("--fast", type=int, required=True)
    parser.add_argument("--output", required=True)
    report = review(**vars(parser.parse_args()))
    print(json.dumps(report, indent=2))
    raise SystemExit(int(report["status"] != "REVIEW_REQUIRED"))

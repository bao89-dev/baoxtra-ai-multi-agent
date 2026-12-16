"""CI-only review receipts. A receipt never authorizes release."""
import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from agency.github_provenance import REPO, WORKFLOW_SHA256, verify_ci_metadata

ROOT = Path(__file__).resolve().parents[1] / "schemas" / "ci"
GENESIS = "0" * 64


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def policy():
    return digest({"workflow": WORKFLOW_SHA256, "scope": "CI_ONLY",
                   "schemas": [json.loads((ROOT / f"{key}-v1.schema.json").read_text())
                               for key in ("evidence", "handoff")]})


def validate_pair(evidence, handoff, task, sha, run):
    """Check structural integrity only. Never use external JSON as proof of origin."""
    for key, record in (("evidence", evidence), ("handoff", handoff)):
        schema = json.loads((ROOT / f"{key}-v1.schema.json").read_text())
        Draft202012Validator(schema).validate(record)
        if (record["task_id"], record["commit_sha"], record["run_id"], record["contract_sha256"]) != (
                task, sha, run, policy()):
            raise ValueError("Context mismatch")
    if handoff["evidence_sha256"] != digest(evidence):
        raise ValueError("Evidence mismatch")
    if evidence["ci_run_url"] != f"https://github.com/{REPO}/actions/runs/{run}":
        raise ValueError("Run URL mismatch")
    if len(set(evidence["job_ids"].values())) != 2:
        raise ValueError("Duplicate job ID")


def append(db, event, expected_tip=None):
    """Serialize writers and validate the existing chain before appending."""
    with closing(sqlite3.connect(db, timeout=10)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS ledger (seq INTEGER PRIMARY KEY, payload TEXT, hash TEXT)")
        tip = GENESIS
        seq = 0
        for number, payload, stored in conn.execute("SELECT seq,payload,hash FROM ledger ORDER BY seq"):
            seq += 1
            if number != seq or digest([seq, tip, payload]) != stored:
                raise ValueError("Ledger integrity failure")
            tip = stored
        if expected_tip is not None and tip != expected_tip:
            raise ValueError("Ledger checkpoint mismatch")
        payload = encode(event).decode()
        tip = digest([seq + 1, tip, payload])
        conn.execute("INSERT INTO ledger VALUES (?,?,?)", (seq + 1, payload, tip))
        return tip


def review(task, sha, run, db, output, expected_tip=None):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", task) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid task or SHA")
    if type(run) is not int or run < 1:
        raise ValueError("Invalid run")
    common = dict(schema_version="1.0", scope="CI_ONLY", task_id=task, target_repo=REPO,
                  commit_sha=sha, run_id=run, contract_sha256=policy(), verifier="BX-MA-001")
    event = dict(**common, recorded_at=datetime.now(timezone.utc).isoformat(), status="BLOCKED")
    report = verify_ci_metadata(REPO, sha, run)
    if report["status"] != "CI_METADATA_VERIFIED":
        event["reasons"] = report["reasons"]
        return dict(status="BLOCKED", checkpoint=append(db, event, expected_tip), reasons=event["reasons"])
    if (report["repo"], report["commit_sha"], report["run_id"], report["verification_level"]) != (
            REPO, sha, run, "CI_METADATA_AND_LOG_DIGEST"):
        raise ValueError("Verifier context mismatch")
    evidence = dict(**common, workflow_id=407700992, result="PASS", exit_code=0,
                    provenance="GITHUB_ACTIONS_VERIFIED", log_path="test-output.txt",
                    ci_run_url=report["run_url"])
    for key in ("job_ids", "run_attempt", "artifact_id", "artifact_sha256", "log_sha256"):
        evidence[key] = report[key]
    handoff = dict(**common, verifier_status="REVIEW_REQUIRED", auto_merge=False,
                   live_execution=False, release_gate="HUMAN_APPROVAL_REQUIRED",
                   evidence_sha256=digest(evidence))
    validate_pair(evidence, handoff, task, sha, run)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    event.update(status="CI_VERIFIED", evidence=evidence, handoff_sha256=digest(handoff))
    tip = append(db, event, expected_tip)
    for name, record in (("evidence", evidence), ("handoff", handoff)):
        with (output / f"{name}-v1.json").open("xb") as stream:
            stream.write(encode(record))
    return dict(status="REVIEW_REQUIRED", checkpoint=tip, scope="CI_ONLY")


def main():
    parser = argparse.ArgumentParser()
    for name in ("task", "sha", "db", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--expected-tip")
    args = parser.parse_args()
    try:
        result = review(**vars(args))
    except Exception as exc:
        result = dict(status="BLOCKED", error=type(exc).__name__)
    print(json.dumps(result))
    return int(result["status"] != "REVIEW_REQUIRED")


if __name__ == "__main__":
    raise SystemExit(main())

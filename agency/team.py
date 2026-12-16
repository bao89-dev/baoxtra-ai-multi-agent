"""Review staged Python feature bundles. Only execute trusted code in a disposable runner."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from agency.ci_review import append, digest
from agency.pm import plan

ROLES = ("Developer A", "Developer B")
GUARDS = dict(auto_merge=False, live_execution=False, dispatch=False, release_gate="HUMAN_APPROVAL_REQUIRED")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(items):
    obj = dict(items)
    check(len(obj) == len(items), "DUPLICATE_KEY")
    return obj


def load(path):
    return json.loads(Path(path).read_text(encoding="utf8"), object_pairs_hook=unique)


def prepare(request, policy, a, b):
    """Policy and test bodies come from the reviewer, never from developer bundles."""
    result = plan(request)
    check(result["status"] == "NEEDS_HUMAN_APPROVAL", "INVALID_PLAN")
    fingerprint = result["plan_sha256"]
    check(isinstance(policy, dict) and set(policy) == {"plan_sha256", "paths", "tests"} and
          policy["plan_sha256"] == fingerprint, "PLAN_MISMATCH")
    contract = result["contract"]
    tasks = {t["id"]: t for t in contract["tasks"] if t["role"] in ROLES}
    check(isinstance(policy["paths"], dict) and set(policy["paths"]) == set(tasks), "TASK_SCOPE")
    tests = policy["tests"]
    check(isinstance(tests, dict) and set(tests) == set(contract["criteria"]), "TEST_COVERAGE")
    check(all(isinstance(body, str) and body.strip() for body in tests.values()), "EMPTY_TEST")
    files = {}
    owners = {}
    for role, bundle in zip(ROLES, (a, b)):
        check(isinstance(bundle, dict) and set(bundle) == {"plan_sha256", "tasks"}
              and bundle["plan_sha256"] == fingerprint, "BUNDLE_MISMATCH")
        expected = {key for key, task in tasks.items() if task["role"] == role}
        check(isinstance(bundle["tasks"], dict) and set(bundle["tasks"]) == expected, "WRONG_ROLE")
        for key, changes in bundle["tasks"].items():
            allowed = policy["paths"][key]
            check(isinstance(allowed, list) and allowed and len(set(allowed)) == len(allowed)
                  and isinstance(changes, dict) and set(changes) == set(allowed), "PATH_SCOPE")
            for path, source in changes.items():
                check(re.fullmatch(r"features/[a-z][a-z0-9_]{0,62}\.py", path), "UNSAFE_PATH")
                check(path not in owners, "FILE_CONFLICT")
                check(isinstance(source, str) and source.strip(), "EMPTY_SOURCE")
                owners[path] = dict(task=key, role=role)
                files[path] = source
    receipt = dict(plan_sha256=fingerprint, base_sha=request["base_sha"],
                   policy_sha256=digest(policy), owners=owners,
                   bundle_sha256=digest([request, policy, a, b]))
    return receipt, files, tests


def run_case(files, body):
    # Each criterion gets a pristine workspace. This is not an OS security sandbox.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "features").mkdir()
        (root / "features/__init__.py").touch()
        for name, source in files.items():
            (root / name).write_text(source, encoding="utf8")
        (root / "test_contract.py").write_text(body, encoding="utf8")
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        try:
            proc = subprocess.run([sys.executable, "-I", "-B", "-m", "unittest", "discover",
                                   "-s", ".", "-p", "test_contract.py", "-v"],
                                  cwd=root, env=env, timeout=10, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, check=False)
        except subprocess.TimeoutExpired:
            return {"status": "TIMEOUT", "exit_code": 124}
    ok = proc.returncode == 0 and re.search(
        rb"(?m)^Ran [1-9][0-9]* tests? in [0-9.]+s\r?\n\r?\nOK\s*\Z", proc.stdout)
    return dict(status="LOCAL_PASS_UNTRUSTED" if ok else "FAILED",
                exit_code=proc.returncode, log_sha256=hashlib.sha256(proc.stdout).hexdigest())


def evaluate(request, policy, a, b, reviewed_sha=None):
    receipt, files, tests = prepare(request, policy, a, b)
    if reviewed_sha is None:
        return dict(**GUARDS, **receipt, status="NEEDS_REVIEW")
    check(reviewed_sha == receipt["bundle_sha256"], "REVIEW_MISMATCH")
    cases = {key: run_case(files, body) for key, body in sorted(tests.items())}
    ok = all(case["status"] == "LOCAL_PASS_UNTRUSTED" for case in cases.values())
    task_status = {}
    for item in receipt["owners"].values():
        key = item["task"]
        prefix = key.removeprefix("dev:") + "."
        passed = all(c["status"] == "LOCAL_PASS_UNTRUSTED" for name, c in cases.items()
                     if name.startswith(prefix))
        task_status[key] = "LOCAL_PASS_UNTRUSTED" if passed else "BLOCKED"
    return dict(**GUARDS, **receipt, cases=cases, tasks=task_status,
                status="LOCAL_PASS_UNTRUSTED" if ok else "BLOCKED")


def main():
    parser = argparse.ArgumentParser()
    for name in ("request", "policy", "a", "b", "db"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--reviewed-sha")
    args = parser.parse_args()
    try:
        inputs = [load(path) for path in (args.request, args.policy, args.a, args.b)]
        result = evaluate(*inputs, reviewed_sha=args.reviewed_sha)
    except (ValueError, TypeError, OSError, RecursionError) as error:
        code = str(error)
        result = dict(**GUARDS, status="BLOCKED", reason=code if re.fullmatch("[A-Z_]+", code) else "INVALID_INPUT")
    try:
        tip = append(args.db, dict(kind="LOCAL_TEAM_REVIEW", result=result))
    except Exception:
        print(json.dumps(dict(**GUARDS, status="BLOCKED", reason="LEDGER_ERROR")))
        return 1
    print(json.dumps(dict(result, checkpoint=tip), indent=2))
    return int(result["status"] == "BLOCKED")


if __name__ == "__main__":
    raise SystemExit(main())

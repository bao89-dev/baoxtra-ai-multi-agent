"""BX-MA-005: fail-closed, review-only gate for V1.4 Python bundles."""
import argparse
import ast
import json
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

from agency.ci_review import append
from agency.team import GUARDS, load, prepare

IMAGE = "baoxtra-gate:1.5"
IMPORTS = {"math", "decimal", "statistics", "typing", "dataclasses", "datetime",
           "json", "collections", "itertools", "re", "enum", "features", "unittest"}
SECRET = re.compile(
    r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|(?:gh[pousr]_|sk-)[a-zA-Z0-9_-]{16,}|"
    r"(?i:\b(?:api_?key|password|token|secret|access_?token)\b\s*(?::\s*str\s*)?=\s*['\"][^'\"]+)"
)
COMMANDS = {
    "lint": ["ruff", "check", "--isolated", "--no-cache", "--select", "E9,F", "."],
    "types": ["python", "-I", "-m", "mypy", "--check-untyped-defs",
              "--no-incremental", "--cache-dir=/tmp/cache", "."],
    "tests": ["python", "-I", "-B", "/opt/check.py"],
}


def scan(source):
    issues = set()
    if SECRET.search(source):
        issues.add("SECRET_PATTERN")
    try:
        tree = ast.parse(source)
        compile(tree, "<bundle>", "exec")
    except (SyntaxError, ValueError, RecursionError):
        return sorted(issues | {"SYNTAX"})
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""] if not node.level else [""]
        else:
            names = []
        if any(name.split(".")[0] not in IMPORTS for name in names):
            issues.add("IMPORT_POLICY")
        if isinstance(node, ast.Name) and node.id in {"exec", "eval", "__import__", "compile"}:
            issues.add("DYNAMIC_CODE")
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value:
            if any(isinstance(t, ast.Name) and re.search(
                    r"(?i)(?:^|_)(?:secret|token|password|api_?key)$", t.id) for t in node.targets):
                issues.add("SECRET_PATTERN")
    return sorted(issues)


def container(root, image, stage):
    name = "bx-" + uuid.uuid4().hex
    args = ["docker", "run", "--rm", "--pull=never", "--name", name,
            "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--user=65534:65534", "--pids-limit=64", "--memory=768m", "--cpus=1",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=64m", "--log-driver=none",
            "--mount", f"type=bind,src={root},dst=/work,readonly", image, *COMMANDS[stage]]
    with tempfile.TemporaryFile() as stream:
        try:
            proc = subprocess.run(args, timeout=45, stdin=subprocess.DEVNULL,
                                  stdout=stream, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", name], timeout=10, capture_output=True)
            return "TIMEOUT"
        if proc.returncode:
            return "FAILED"
        if stage == "tests":
            stream.seek(0)
            if stream.read(128) != b"TESTS_COMPLETED\n":
                return "NO_TEST_RECEIPT"
    return "OK"


def sandbox(files, tests, checks):
    image = subprocess.run(["docker", "image", "inspect", "--format={{.Id}}", IMAGE],
                           timeout=10, capture_output=True, text=True, check=True).stdout.strip()
    if not re.fullmatch("sha256:[0-9a-f]{64}", image):
        raise ValueError("INVALID_IMAGE")
    checks["image"] = image
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        root.chmod(0o755)
        (root / "features").mkdir(mode=0o755)
        (root / "features").chmod(0o755)
        for path, content in {**files, "features/__init__.py": ""}.items():
            (root / path).write_text(content, encoding="utf8")
            (root / path).chmod(0o644)
        for number, (_, body) in enumerate(sorted(tests.items()), 1):
            path = root / f"case_{number}.py"
            path.write_text(body, encoding="utf8")
            path.chmod(0o644)
        for stage in ("lint", "types"):
            checks[stage] = container(root, image, stage)
            if checks[stage] != "OK":
                return False
        for number in range(1, len(tests) + 1):
            (root / f"case_{number}.py").unlink()
        checks["tests"] = {}
        for key, body in sorted(tests.items()):
            path = root / "test_contract.py"
            path.write_text(body, encoding="utf8")
            path.chmod(0o644)
            checks["tests"][key] = container(root, image, "tests")
        return all(value == "OK" for value in checks["tests"].values())


def gate(inputs, reviewed_sha=None):
    report = dict(**GUARDS, status="BLOCKED", version="BX-MA-005.1", checks={})
    try:
        receipt, files, tests = prepare(*inputs)
        report.update(receipt)
        sources = {**files, **{"test:" + k: v for k, v in tests.items()}}
        if len(files) > 50 or len(tests) > 20 or sum(len(s) for s in sources.values()) > 200000:
            return dict(report, reason="SIZE_LIMIT")
        issues = {key: errors for key, body in sources.items() if (errors := scan(body))}
        report["checks"]["static"] = "FAILED" if issues else "OK"
        if issues:
            return dict(report, reason="STATIC_REJECTED", issues=issues)
        if reviewed_sha is None:
            return dict(report, status="NEEDS_REVIEW")
        if reviewed_sha != receipt["bundle_sha256"]:
            return dict(report, reason="REVIEW_MISMATCH")
        if not sandbox(files, tests, report["checks"]):
            return dict(report, reason="SANDBOX_CHECK_FAILED")
        return dict(report, status="LOCAL_PASS_UNTRUSTED")
    except (OSError, subprocess.SubprocessError):
        return dict(report, reason="SANDBOX_UNAVAILABLE")
    except (ValueError, TypeError, RecursionError, OverflowError):
        return dict(report, reason="INVALID_BUNDLE")


def main():
    parser = argparse.ArgumentParser()
    for key in ("request", "policy", "a", "b", "db"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--reviewed-sha")
    args = parser.parse_args()
    try:
        report = gate([load(p) for p in (args.request, args.policy, args.a, args.b)], args.reviewed_sha)
    except (OSError, ValueError, RecursionError):
        report = dict(**GUARDS, status="BLOCKED", reason="INVALID_INPUT")
    try:
        tip = append(args.db, dict(kind="LOCAL_FAST_GATE", report=report))
    except Exception:
        print(json.dumps(dict(**GUARDS, status="BLOCKED", reason="LEDGER_ERROR")))
        return 1
    print(json.dumps(dict(report, checkpoint=tip), indent=2))
    return int(report["status"] != "LOCAL_PASS_UNTRUSTED")


if __name__ == "__main__":
    raise SystemExit(main())

"""V1.7.1. Single-provider advisory review of the pinned example only."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import getpass
import json
from pathlib import Path
import sqlite3
import warnings

from agency import model_api as api
from agency.ci_review import digest
from agency.pm import plan
from agency.team import GUARDS, check, load, prepare

MODEL = "gemini-3.1-flash-lite"
PIN = "bb572fdf572d0eb7d403a04ea3718723792a8f7cd78466dd4d198748888f6bc0"
ROOT = Path(__file__).resolve().parents[1] / "examples/team"
MAX_INPUT, MAX_OUTPUT = 4096, 512
DAILY_TOKENS = MAX_INPUT + MAX_OUTPUT
HOME = Path.home() / "BaoXtra-Gemini-171"


def example():
    return [load(ROOT / f"{name}.json") for name in ("request", "policy", "a", "b")]


def preview(items):
    receipt, _, tests = prepare(*items)
    check(receipt["bundle_sha256"] == PIN, "UNREVIEWED_INPUT")
    contract = plan(items[0])["contract"]
    criteria = contract["criteria"]
    check(set(criteria) == set(tests) and "tests" in {
        t["id"] for t in contract["tasks"] if t["role"] == "Tester"}, "TEST_SCOPE")
    prompt = (
        'Review the following PM acceptance criteria as a test adviser. '
        'Suggest one additional boundary test in Vietnamese. Return only a single JSON '
        'object with keys "vote" (OK, REVISE or BLOCK) and "note" (1-300 characters). '
        'Do not use Markdown or execute tasks. Data: ' +
        json.dumps(dict(criteria=criteria, tester_ids=sorted(tests)), ensure_ascii=False, sort_keys=True)
    )
    check(len(prompt.encode()) + 512 <= MAX_INPUT, "INPUT_LIMIT")
    return dict(**GUARDS, scope="GEMINI_ADVISORY_ONLY", council_approved=False,
                version="BX-MA-007.1", status="PREVIEW", model=MODEL, calls=0,
                plan_sha256=receipt["plan_sha256"], policy_sha256=receipt["policy_sha256"],
                bundle_sha256=PIN, tester_ids=sorted(tests), prompt=prompt,
                fingerprint=digest([MODEL, PIN, prompt, MAX_INPUT, MAX_OUTPUT]),
                billing="UNVERIFIED", local_daily_tokens=DAILY_TOKENS)


def run(*, confirmed, key, fingerprint):
    result = dict(**GUARDS, scope="GEMINI_ADVISORY_ONLY", council_approved=False,
                  calls=0, status="BLOCKED", reason="PREFLIGHT")
    try:
        info = preview(example())
        prompt = info.pop("prompt")
        result.update(info, status="BLOCKED")
        check(confirmed is True and fingerprint == info["fingerprint"], "CONFIRMATION")
        check(key and key.isascii() and not any(c.isspace() for c in key), "KEY")
        HOME.mkdir(parents=True, exist_ok=True)
        result["reason"] = "LEDGER"
        with closing(sqlite3.connect(HOME / "usage.sqlite", timeout=5)) as db:
            now = datetime.now(timezone.utc)
            day = now.date().isoformat()
            result["utc"] = now.isoformat()
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS daily (day TEXT PRIMARY KEY, "
                           "status TEXT, tokens INTEGER, record TEXT)")
                if db.execute("SELECT 1 FROM daily WHERE day=?", (day,)).fetchone():
                    return dict(result, reason="LOCAL_DAY_LIMIT")
                db.execute("INSERT INTO daily VALUES (?, 'PENDING', ?, NULL)", (day, DAILY_TOKENS))
            result.update(calls=1, reason="UNCONFIRMED_RESPONSE")
            tokens = DAILY_TOKENS
            try:
                data = api.send("gemini", MODEL, prompt, MAX_OUTPUT, api_key=key)
                result.update(http=200, reason="INVALID_REPLY")
                vote, inp, out = api.parse("gemini", data)
                result.update(input_tokens=inp, output_tokens=out, total_tokens=inp + out)
                tokens = max(tokens, inp + out)
                result["reason"] = "TOKEN_LIMIT"
                check(inp <= MAX_INPUT and out <= MAX_OUTPUT, "TOKEN_LIMIT")
                tokens = inp + out
                result.update(connection="PASS_GEMINI_ONLY", vote=vote["vote"],
                              note_sha256=digest(vote["note"]))
                if vote["vote"] == "BLOCK":
                    result["reason"] = "MODEL_VETO"
                else:
                    result["status"] = ("REVISION_REQUIRED" if vote["vote"] == "REVISE"
                                        else "ADVISORY_ONLY")
                    result.pop("reason")
            except api.ProviderError as error:
                result.update(http=error.status,
                              reason="QUOTA_OR_RATE_LIMIT" if error.status == 429 else "HTTP")
            except Exception:
                pass  # Preserve the reservation and never expose raw provider errors.
            with db:
                db.execute("UPDATE daily SET status=?,tokens=?,record=? WHERE day=?",
                           (result["status"], tokens, json.dumps(result), day))
            (HOME / f"{day}.json").write_text(json.dumps(result, indent=2), encoding="utf8")
            if result.get("connection") == "PASS_GEMINI_ONLY":
                # Advisory, never executed. Do not include free text in exported evidence.
                note = vote["note"].replace(key, "[redacted]")
                print("Gợi ý chưa xác minh:", "".join(c for c in note if c.isprintable()))
            return result
    except Exception:
        return dict(result, status="BLOCKED", reason="PREFLIGHT_OR_LEDGER")


def interactive():
    info = preview(example())
    print(info["prompt"])
    print("Chỉ dùng dự án Gemini Free Tier. Máy này giới hạn một lượt mỗi ngày UTC.")
    if input("Gõ FREE nếu đã kiểm tra Free Tier, Enter để dừng: ").strip().upper() != "FREE":
        return dict(info, status="CANCELLED")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass("Gemini API Key (ẩn): ").strip()
    return run(confirmed=True, key=key, fingerprint=info["fingerprint"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--interactive", action="store_true")
    args = parser.parse_args()
    try:
        report = interactive() if args.interactive else preview(example())
    except (Exception, KeyboardInterrupt):
        report = dict(status="BLOCKED", reason="INPUT", council_approved=False)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    raise SystemExit(int(report["status"] not in ("PREVIEW", "ADVISORY_ONLY")))

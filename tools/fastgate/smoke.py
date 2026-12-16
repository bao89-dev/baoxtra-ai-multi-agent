"""Exercise actual container checks with fixed synthetic inputs."""
from agency.fast_gate import sandbox


def main():
    for stage, source in [
        ("lint", "value = undefined_name"),
        ("types", "value: int = 'wrong'"),
        ("tests", "value = 0"),
    ]:
        checks = {}
        passed = sandbox({"features/value.py": source}, {"case": "class Empty: pass"}, checks)
        expected = {"case": "FAILED"} if stage == "tests" else "FAILED"
        if passed or checks.get(stage) != expected:
            raise RuntimeError(f"Unexpected outcome at {stage}: {checks}")
        print(stage, "blocked as expected")


if __name__ == "__main__":
    main()

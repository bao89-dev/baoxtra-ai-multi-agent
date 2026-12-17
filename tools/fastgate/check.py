"""Container-only unittest entry point. Never forward candidate output."""
import os
import sys
import unittest

sys.path.insert(0, "/work")
suite = unittest.defaultTestLoader.discover(".", pattern="test_contract.py")
with open(os.devnull, "w") as sink:
    result = unittest.TextTestRunner(stream=sink).run(suite)
if not result.testsRun or result.skipped or not result.wasSuccessful():
    raise SystemExit(1)
print("TESTS_COMPLETED", flush=True)

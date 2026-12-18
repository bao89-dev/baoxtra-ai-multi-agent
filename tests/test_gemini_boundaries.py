"""Offline PM/Tester revision for #20. Keep the reviewed Colab bundle immutable."""
import unittest

from agency import gemini_free as gf
from agency.pm import plan
from agency.team import prepare, run_case


API = """def response_status(fetch):
    try:
        reply = fetch()
    except TimeoutError:
        return 'BLOCKED'
    if type(reply) is not tuple or len(reply) != 2:
        return "BLOCKED"
    code, value = reply
    return status(value) if type(code) is int and code == 200 else 'BLOCKED'
"""
CASES = """import unittest
from unittest.mock import Mock
from features.status import response_status
from features.labels import label


class Boundary(unittest.TestCase):
    def test_matrix(self):
        for code, value in [(200, None), (200, ''), (200, ' '), (200, []),
                            (200, {}), (200, False), (200, 1), (200, 'true'),
                            (404, True), (500, True), (204, True), (200.0, True)]:
            with self.subTest(code=code, value=value):
                self.verify(Mock(return_value=(code, value)), 'BLOCKED', 'Chưa xác minh')
        self.verify(Mock(return_value=None), "BLOCKED", "Chưa xác minh")
        self.verify(Mock(side_effect=TimeoutError), 'BLOCKED', 'Chưa xác minh')
        self.verify(Mock(return_value=(200, True)), 'REVIEW_REQUIRED', 'Chờ duyệt')

    def verify(self, fetch, state, text):
        actual = response_status(fetch)
        fetch.assert_called_once_with()
        CHECK
"""


def proposal():
    request, policy, a, b = gf.example()
    gf.preview((request, policy, a, b))
    request["features"][0]["criteria"] = [
        "Chỉ HTTP 200 với boolean true được REVIEW_REQUIRED. Null, chuỗi hoặc mảng rỗng, "
        "sai kiểu, HTTP 404, lỗi máy chủ hay timeout đều BLOCKED. Không tự thử lại."]
    request["features"][1]["criteria"] = [
        "BLOCKED kể cả timeout và mảng rỗng hiển thị Chưa xác minh. "
        "REVIEW_REQUIRED hiển thị Chờ duyệt. Không tự duyệt."]
    sha = plan(request)["plan_sha256"]
    for item in (policy, a, b):
        item["plan_sha256"] = sha
    a["tasks"]["dev:API"]["features/status.py"] += "\n\n" + API
    policy["tests"] = {
        "API.1": CASES.replace("CHECK", "self.assertEqual(actual, state)"),
        "UI.1": CASES.replace("CHECK", "self.assertEqual(label(actual), text)"),
    }
    return prepare(request, policy, a, b)


class AdvisoryBoundaries(unittest.TestCase):
    def test_api(self):
        receipt, files, tests = proposal()
        self.assertNotEqual(receipt["bundle_sha256"], gf.PIN)
        self.assertEqual(run_case(files, tests["API.1"])["exit_code"], 0)

    def test_labels(self):
        _, files, tests = proposal()
        self.assertEqual(run_case(files, tests["UI.1"])["exit_code"], 0)

    def test_reject_false_positive(self):
        _, files, tests = proposal()
        files["features/status.py"] = files["features/status.py"].replace("value is True", "value")
        for body in tests.values():
            self.assertEqual(run_case(files, body)["status"], "FAILED")

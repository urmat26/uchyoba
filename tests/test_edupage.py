import json
import os
import unittest
from unittest.mock import patch

from common import load_mod

ep = load_mod("edupage")


class FakeResp:
    def __init__(self, html):
        self.content = html.encode("utf-8")


class FakeSession:
    def __init__(self, html):
        self.html = html

    def get(self, url, timeout=None):
        assert timeout is not None, "у запроса должен быть таймаут"
        return FakeResp(self.html)


class FakeEp:
    subdomain = "ntsca"

    def __init__(self, html):
        self.session = FakeSession(html)


class ParseGradeTests(unittest.TestCase):
    def test_plain_and_decimal(self):
        self.assertEqual(ep.parse_grade("5"), ("5", None, ""))
        self.assertEqual(ep.parse_grade("12,5"), ("12.5", None, ""))
        self.assertEqual(ep.parse_grade(" 8 "), ("8", None, ""))

    def test_fraction(self):
        self.assertEqual(ep.parse_grade("0.44/1"), ("0.44", 1.0, ""))
        self.assertEqual(ep.parse_grade("1,5 / 3"), ("1.5", 3.0, ""))

    def test_empty_and_text(self):
        self.assertEqual(ep.parse_grade(""), (None, None, ""))
        self.assertEqual(ep.parse_grade("похвала"), ("похвала", None, ""))

    def test_comment(self):
        self.assertEqual(ep.parse_grade("12 (контрольная)"), ("12", None, "контрольная"))


class ParseExtraTests(unittest.TestCase):
    def test_max_from_event(self):
        self.assertEqual(ep.parse_max({"p_typ_udalosti": "2", "p_vaha": "20"}), 20.0)
        self.assertEqual(ep.parse_max({"p_typ_udalosti": "3", "p_vaha_body": "15"}), 15.0)
        self.assertIsNone(ep.parse_max({}))

    def test_module(self):
        self.assertEqual(ep.parse_module({"p_meno": "Работа / Модуль 2"}, {}), 2)
        self.assertEqual(ep.parse_module({}, {}), 0)


class ReadGradesTests(unittest.TestCase):
    def test_read_grades(self):
        data = {
            "vsetkyUdalosti": {"edupage": {
                "1": {"PredmetID": 5, "p_typ_udalosti": "2", "p_vaha": "20", "p_meno": "Модуль 2"},
                "2": {"PredmetID": None},
                "3": {"PredmetID": 5},
                "4": {"PredmetID": 5},
            }},
            "vsetkyZnamky": [
                {"udalostid": "1", "data": "0.44/1", "datum": "2026-10-14"},
                {"udalostid": "2", "data": "5", "datum": "2026-10-15"},
                {"udalostid": "3", "data": "", "datum": "2026-10-16"},
                {"udalostid": "4", "data": "похвала", "datum": "2026-10-17"},
            ],
        }
        html = "<script>foo.znamkyStudentViewer(" + json.dumps(data) + ");</script>"
        grades, skip = ep.read_grades(FakeEp(html))
        self.assertEqual(len(grades), 1)
        self.assertEqual(grades[0]["v"], "0.44")
        self.assertEqual(grades[0]["max"], 1.0)
        self.assertEqual(grades[0]["mod"], 2)
        self.assertEqual(grades[0]["date"], "2026-10-14")
        self.assertEqual(set(grades[0]), {"eid", "subject", "v", "max", "mod", "date", "note"})
        self.assertEqual(skip, {"bad": 0, "no_subject": 1, "no_data": 1, "not_number": 1})

    def test_bad_html(self):
        with self.assertRaises(ValueError):
            ep.read_grades(FakeEp("<html>логин</html>"))


class GateTests(unittest.TestCase):
    def test_password_required(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ep.gate({})[0], 500)
        with patch.dict(os.environ, {"APP_PASSWORD": "123"}):
            self.assertEqual(ep.gate({})[0], 401)
            self.assertIsNone(ep.gate({"x-pass": "123"}))

    def test_bad_subdomain_without_network(self):
        with patch.dict(os.environ, {"APP_PASSWORD": "123"}):
            code, obj = ep.run({"x-pass": "123"}, {"school": "https://evil.example", "user": "u", "pass": "p"})
        self.assertEqual(code, 400)
        self.assertIn("школы", obj["error"])


if __name__ == "__main__":
    unittest.main()

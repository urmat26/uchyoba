import io
import json
import os
import unittest
from unittest.mock import patch

from common import load_mod

ai = load_mod("ai")
H = {"x-pass": "123"}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class AiTests(unittest.TestCase):
    def test_gate(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ai.run({}, {"task": "note", "text": "тема"})[0], 500)
        with patch.dict(os.environ, {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}):
            self.assertEqual(ai.run({}, {"task": "note", "text": "тема"})[0], 401)

    def test_validation(self):
        with patch.dict(os.environ, {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}):
            self.assertEqual(ai.run(H, {"task": "нет", "text": "тема"})[0], 400)
            self.assertEqual(ai.run(H, {"task": "note", "text": "  "})[0], 400)
            self.assertEqual(ai.run(H, {"task": "note", "text": "х" * 1501})[0], 400)

    def test_success_and_groq_error(self):
        answer = json.dumps({"choices": [{"message": {"content": "конспект"}}]}).encode()
        env = {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}
        with patch.dict(os.environ, env), patch.object(ai.urllib.request, "urlopen", return_value=FakeResponse(answer)):
            self.assertEqual(ai.run(H, {"task": "note", "text": "тема"}), (200, {"text": "конспект"}))
        with patch.dict(os.environ, env), patch.object(ai.urllib.request, "urlopen", side_effect=OSError("нет сети")):
            code, obj = ai.run(H, {"task": "note", "text": "тема"})
        self.assertEqual(code, 502)
        self.assertIn("Groq", obj["error"])

    def test_rate_limit(self):
        env = {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}
        ai._RATE.clear()
        answer = json.dumps({"choices": [{"message": {"content": "ок"}}]}).encode()
        with patch.dict(os.environ, env), patch.object(ai.urllib.request, "urlopen", return_value=FakeResponse(answer)):
            codes = [ai.run(H, {"task": "note", "text": "тема"}, ip="1.2.3.4")[0] for _ in range(9)]
        self.assertEqual(codes[-1], 429)


if __name__ == "__main__":
    unittest.main()

import json
import os
import unittest
from unittest.mock import patch

from common import load_mod

photo = load_mod("photo")
H = {"x-pass": "123"}
IMG = "data:image/jpeg;base64," + "a" * 100
NOTE = {"title": "Тема", "sections": [], "terms": [], "check": []}


class PhotoTests(unittest.TestCase):
    def test_gate(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(photo.run({}, {"images": [IMG]})[0], 500)
        with patch.dict(os.environ, {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}):
            self.assertEqual(photo.run({}, {"images": [IMG]})[0], 401)

    def test_input_limits(self):
        env = {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}
        with patch.dict(os.environ, env):
            self.assertEqual(photo.run(H, {})[0], 400)
            self.assertEqual(photo.run(H, {"images": []})[0], 400)
            self.assertEqual(photo.run(H, {"images": [IMG] * 5})[0], 400)
            self.assertEqual(photo.run(H, {"images": ["http://site/img.jpg"]})[0], 400)
            self.assertEqual(photo.run(H, {"images": ["data:image/png;base64," + "a" * (photo.MAX_IMAGE_CHARS + 1)]})[0], 400)

    def test_success(self):
        env = {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}
        answer = "Вот: " + json.dumps(NOTE)
        with patch.dict(os.environ, env), patch.object(photo, "http_json", return_value={"choices": [{"message": {"content": answer}}]}) as mock:
            code, obj = photo.run(H, {"images": [IMG], "subject": "Физика"})
        self.assertEqual(code, 200)
        self.assertEqual(obj["note"]["title"], "Тема")
        self.assertEqual(mock.call_count, 1)  # только Groq, без лишних запросов к Викимедии

    def test_rate_limit(self):
        env = {"APP_PASSWORD": "123", "GROQ_API_KEY": "x"}
        photo._RATE.clear()
        answer = json.dumps(NOTE)
        with patch.dict(os.environ, env), patch.object(photo, "http_json", return_value={"choices": [{"message": {"content": answer}}]}):
            codes = [photo.run(H, {"images": [IMG]}, ip="5.6.7.8")[0] for _ in range(6)]
        self.assertEqual(codes[-1], 429)


if __name__ == "__main__":
    unittest.main()

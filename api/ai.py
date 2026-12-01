# Объяснения и тесты через Groq API. Ключ только в переменной окружения GROQ_API_KEY.
import json
import os
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler

PROMPTS = {
    "note": "Составь короткий понятный конспект по теме для школьника 8 класса: главное, определения, 1-2 примера. Пиши по-русски.",
    "test": "Составь мини-тест из 5 вопросов по теме с вариантами ответов. Правильные ответы дай в конце списком. Пиши по-русски.",
    "simple": "Объясни тему простыми словами, как другу. Если текст на английском или кыргызском, переведи ключевые слова на русский и объясни. Пиши по-русски.",
}
MAX_BODY = 16 * 1024
MAX_TEXT = 1500
MAX_REQUESTS_PER_MIN = 8
_RATE = {}


def gate(headers):
    need = os.environ.get("APP_PASSWORD")
    if not need:
        return 500, {"error": "На сервере не задан APP_PASSWORD"}
    if headers.get("x-pass") != need:
        return 401, {"error": "Неверный пароль приложения"}
    return None


def ip_of(headers, handler=None):
    fwd = headers.get("x-forwarded-for") or ""
    if fwd:
        return fwd.split(",")[0].strip()
    return (getattr(handler, "client_address", None) or ["local"])[0]


def rate_limited(ip):
    if not ip:
        return False
    now = time.time()
    hits = [t for t in _RATE.get(ip, []) if now - t < 60]
    if len(hits) >= MAX_REQUESTS_PER_MIN:
        _RATE[ip] = hits
        return True
    hits.append(now)
    _RATE[ip] = hits
    return False


def run(headers, body, ip=None):
    err = gate(headers)
    if err:
        return err
    if rate_limited(ip):
        return 429, {"error": "Слишком много запросов. Подожди минуту."}
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return 500, {"error": "Не задан GROQ_API_KEY"}
    task, text = body.get("task"), body.get("text")
    if task not in PROMPTS:
        return 400, {"error": "Неверный запрос"}
    if not isinstance(text, str) or not text.strip():
        return 400, {"error": "Нет текста темы"}
    if len(text) > MAX_TEXT:
        return 400, {"error": "Тема слишком длинная (до %d символов)" % MAX_TEXT}
    payload = json.dumps({
        "model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "temperature": 0.4,
        "max_tokens": 900,
        "messages": [
            {"role": "system", "content": PROMPTS[task]},
            {"role": "user", "content": "Предмет: %s\nТема: %s" % (str(body.get("subject", ""))[:80], text.strip())},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions", data=payload,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key, "User-Agent": "study-helper/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            d = json.load(r)
        return 200, {"text": d["choices"][0]["message"]["content"]}
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        return 502, {"error": "Groq: " + (msg or str(e.code))[:200]}
    except Exception as e:
        return 502, {"error": "Не удалось связаться с Groq (" + type(e).__name__ + ")"}


class handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        out = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n < 0 or n > MAX_BODY:
            return self._send(413, {"error": "Слишком большой запрос"})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        code, obj = run(self.headers, body, ip_of(self.headers, self))
        self._send(code, obj)

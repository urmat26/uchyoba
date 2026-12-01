# Фото конспекта/доски/учебника -> структурированный конспект на русском + картинки с Wikimedia Commons.
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

UA = "study-helper/0.2 (personal study project)"
PROMPT = """Ты помощник школьника. На фото тетрадь, доска или страница учебника (текст может быть на русском, кыргызском или английском).
Прочитай всё и составь чёткий конспект ПО-РУССКИ (английские и кыргызские термины переведи и дай оригинал в скобках).
Не выдумывай то, чего нет на фото, но можно коротко пояснить сложное.
Верни ТОЛЬКО JSON без пояснений и без ```:
{"title":"тема","sections":[{"h":"заголовок блока","points":["короткий пункт","..."],"img":"запрос на английском для поиска схемы или иллюстрации на Wikimedia Commons или null"}],"terms":[{"w":"термин","d":"определение"}],"check":["вопрос для самопроверки","..."]}
Правила: 3-6 блоков, в каждом 2-6 коротких пунктов; img только там, где схема реально помогает (не больше 3 на весь конспект), запрос из 2-4 слов; 3-8 терминов; 3-5 вопросов."""
MAX_BODY = 16 * 1024 * 1024
MAX_IMAGES = 4
MAX_IMAGE_CHARS = 3_000_000  # примерно 2.2 МБ на фото после base64
IMAGE_RE = re.compile(r"^data:image/(jpeg|jpg|png|webp|gif);base64,", re.I)
MAX_REQUESTS_PER_MIN = 5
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


def http_json(url, data=None, headers=None, timeout=40):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def find_image(q):
    qs = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": q + " filetype:bitmap|drawing", "gsrlimit": 4, "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata", "iiurlwidth": 700})
    try:
        d = http_json("https://commons.wikimedia.org/w/api.php?" + qs, headers={"User-Agent": UA}, timeout=10)
        for pg in sorted((d.get("query") or {}).get("pages", {}).values(), key=lambda x: x.get("index", 99)):
            ii = (pg.get("imageinfo") or [{}])[0]
            if ii.get("mime", "").startswith("image/") and ii.get("thumburl"):
                md = ii.get("extmetadata") or {}
                strip = lambda k: re.sub(r"<[^>]+>", "", (md.get(k) or {}).get("value", ""))[:80]
                return {"url": ii["thumburl"], "page": ii.get("descriptionurl", ""),
                        "license": strip("LicenseShortName"), "author": strip("Artist")}
    except Exception:
        pass
    return None


def run(headers, body, ip=None):
    err = gate(headers)
    if err:
        return err
    if rate_limited(ip):
        return 429, {"error": "Слишком много запросов. Подожди минуту."}
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return 500, {"error": "Не задан GROQ_API_KEY"}
    imgs = body.get("images") or []
    if not isinstance(imgs, list) or not imgs:
        return 400, {"error": "Нет фото"}
    if len(imgs) > MAX_IMAGES:
        return 400, {"error": "Можно загрузить не больше %d фото" % MAX_IMAGES}
    clean = []
    for img in imgs:
        if not isinstance(img, str) or not IMAGE_RE.match(img):
            return 400, {"error": "Нужен файл JPEG, PNG, WebP или GIF"}
        if len(img) > MAX_IMAGE_CHARS:
            return 400, {"error": "Одно фото слишком большое (до 2 МБ)"}
        clean.append(img)
    content = [{"type": "text", "text": PROMPT + "\nПредмет: " + str(body.get("subject", ""))[:80]}]
    content += [{"type": "image_url", "image_url": {"url": i}} for i in clean]
    payload = json.dumps({"model": os.environ.get("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"),
                          "temperature": 0.3, "max_tokens": 2200,
                          "messages": [{"role": "user", "content": content}]}).encode("utf-8")
    try:
        d = http_json("https://api.groq.com/openai/v1/chat/completions", payload,
                      {"Content-Type": "application/json", "Authorization": "Bearer " + key, "User-Agent": UA})
        txt = d["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        try:
            msg = json.load(e).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        return 502, {"error": "Groq: " + (msg or str(e.code))[:200]}
    except Exception as e:
        return 502, {"error": "Не удалось связаться с Groq (%s)" % type(e).__name__}
    try:
        a, b = txt.index("{"), txt.rindex("}")
        note = json.loads(txt[a:b + 1])
    except Exception:
        return 502, {"error": "Модель вернула не тот формат, попробуй ещё раз или другое фото"}
    for sec in note.get("sections", [])[:3]:
        q = sec.get("img")
        sec["image"] = find_image(q) if q and isinstance(q, str) else None
    return 200, {"note": note}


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

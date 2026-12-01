# Импорт оценок из Edupage. Вход делает неофициальная библиотека edupage-api,
# а оценки читаются своим терпимым разбором: одна странная запись не ломает всё.
# Пароль EduPage нигде не сохраняется и не пишется в логи.
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler

MAX_BODY = 64 * 1024
MAX_LOGINS_PER_MIN = 6
_RATE = {}
SUB_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$", re.I)
FRACTION_RE = re.compile(r"^([\d.,]+)\s*/\s*([\d.,]+)$")
NUMBER_RE = re.compile(r"^[\d.]+$")


def gate(headers):
    """Обязательный пароль приложения: без APP_PASSWORD API не работает."""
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
    """Простая защита от частых попыток входа (память процесса)."""
    if not ip:
        return False
    now = time.time()
    hits = [t for t in _RATE.get(ip, []) if now - t < 60]
    if len(hits) >= MAX_LOGINS_PER_MIN:
        _RATE[ip] = hits
        return True
    hits.append(now)
    _RATE[ip] = hits
    return False


def parse_grade(raw):
    """Оценка -> (значение, максимум или None, заметка). Поддерживает 5, 12,5, 0.44/1."""
    text = (raw or "").strip()
    if not text:
        return None, None, ""
    text, sep, tail = text.partition(" (")
    comment = tail.rsplit(")", 1)[0] if sep else ""
    text = text.strip()
    m = FRACTION_RE.match(text)
    if m:
        value = m.group(1).replace(",", ".")
        try:
            mx = float(m.group(2).replace(",", "."))
        except ValueError:
            mx = None
    else:
        value, mx = text.replace(",", "."), None
    return value, mx, comment


def parse_max(det):
    """Максимум из данных события, если в строке оценки дроби не было."""
    typ = str(det.get("p_typ_udalosti"))
    try:
        if typ == "2":
            return float(det.get("p_vaha"))
        if typ == "3":
            return float(det.get("p_vaha_body"))
    except (TypeError, ValueError):
        pass
    return None


def parse_module(det, grade):
    m = re.search(r"Модуль\s*(\d)", json.dumps([det, grade], ensure_ascii=False))
    return int(m.group(1)) if m else 0


def read_grades(ep):
    url = "https://%s.edupage.org/znamky/" % ep.subdomain
    html = ep.session.get(url, timeout=15).content.decode("utf-8", "replace")
    marker = ".znamkyStudentViewer("
    if marker not in html:
        raise ValueError("На странице оценок нет данных (возможно, нужен другой вход)")
    rest = html.split(marker, 1)[1].lstrip()
    data, _ = json.JSONDecoder().raw_decode(rest)

    events = ((data.get("vsetkyUdalosti") or {}).get("edupage")) or {}
    names, out = {}, []
    # skip — сколько записей пропущено и по какой причине
    skip = {"bad": 0, "no_subject": 0, "no_data": 0, "not_number": 0}
    for g in data.get("vsetkyZnamky") or []:
        try:
            eid = str(g.get("udalostid") or "")
            if not eid:
                skip["bad"] += 1
                continue
            det = events.get(eid) or {}
            pid = det.get("PredmetID")
            if pid is None or pid == "vsetky":
                skip["no_subject"] += 1
                continue
            if pid not in names:
                try:
                    from edupage_api.dbi import DbiHelper
                    names[pid] = DbiHelper(ep).fetch_subject_name(int(pid)) or ""
                except Exception:
                    names[pid] = ""
            value, mx, comment = parse_grade(g.get("data"))
            if value is None:
                skip["no_data"] += 1
                continue
            if mx is None:
                mx = parse_max(det)
            if not NUMBER_RE.match(value):
                skip["not_number"] += 1
                continue
            out.append({
                "eid": eid,
                "subject": names[pid] or ("Предмет " + str(pid)),
                "v": value,
                "max": mx,
                "mod": parse_module(det, g),
                "date": str(g.get("datum") or "")[:10],
                "note": det.get("p_meno") or comment or "",
            })
        except Exception:
            skip["bad"] += 1
    return out, skip


def run(headers, body, ip=None):
    err = gate(headers)
    if err:
        return err
    if rate_limited(ip):
        return 429, {"error": "Слишком много попыток входа. Подожди минуту."}

    school = str(body.get("school") or os.environ.get("EDUPAGE_SCHOOL") or "").strip().lower()
    if school.endswith(".edupage.org"):
        school = school[:-len(".edupage.org")]
    user = str(body.get("user") or os.environ.get("EDUPAGE_USER") or "").strip()
    pw = body.get("pass") or os.environ.get("EDUPAGE_PASS") or ""
    if not SUB_RE.match(school):
        return 400, {"error": "Некорректный поддомен школы (например: ntsca)"}
    if not (user and pw):
        return 400, {"error": "Нужны логин и пароль EduPage"}
    if len(user) > 100 or len(str(pw)) > 200:
        return 400, {"error": "Слишком длинный логин или пароль"}

    try:
        from edupage_api import Edupage
        from edupage_api.exceptions import BadCredentialsException, CaptchaException
        ep = Edupage(request_timeout=10)
        two_factor = ep.login(user, pw, school)
    except BadCredentialsException:
        return 502, {"error": "EduPage не пустил: неверный логин или пароль. Проверь школу, логин и пароль (и раскладку клавиатуры)."}
    except CaptchaException:
        return 502, {"error": "EduPage просит капчу — зайди в дневник через браузер и попробуй позже."}
    except Exception as e:
        # В лог только тип ошибки, без данных пользователя
        print("edupage: ошибка входа (%s)" % type(e).__name__, flush=True)
        return 502, {"error": "Не удалось войти в EduPage (%s). Проверь интернет и поддомен школы." % type(e).__name__}
    if two_factor is not None:
        return 502, {"error": "Для этого аккаунта включён двухфакторный вход, библиотека его не поддерживает"}
    try:
        grades, skip = read_grades(ep)
        return 200, {"grades": grades, "skip": skip}
    except Exception as e:
        print("edupage: ошибка чтения оценок (%s)" % type(e).__name__, flush=True)
        return 502, {"error": "Не удалось прочитать оценки (%s)." % type(e).__name__}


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

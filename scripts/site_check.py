"""Проверка сайта снаружи, как посетитель (docs/21, раздел 1.5).

    py scripts/site_check.py https://адрес            # сайт на сервере
    py scripts/site_check.py --local                  # тот же сайт одним процессом на этом компьютере, без модели

Что проходит: сервисы живы → вход гостем → «сколько денег на счёте» → «заплати … 800 за аренду» → подпись кодом из окна
«телефон» → документ исполнен → журнал запроса → целостность; двое гостей не видят друг друга; служебное, пульт сбоев,
демо-вход и вход для других ИИ закрыты; вход сотрудника — только по паролю. С паролем сотрудника из переменной
окружения HW_CHECK_STAFF_PASSWORD (роль администратора) проверяется и «Обзор» пульта; пароль нигде не печатается.
Вход гостей выключен человеком («Тестирование закрыто») — это не ошибка: проверяется, что он и правда закрыт, а путь
гостя пропускается (с паролем клиента в HW_CHECK_CLIENT_PASSWORD — путь клиента).
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
SAY_BALANCE = "сколько денег на счёте"
SAY_PAY = "заплати Ковалёву 800 за аренду"


class Site:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.failed = 0
        self.done = 0

    def call(self, method: str, path: str, body: Any = None, token: str | None = None) -> tuple[int, Any, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)  # noqa: S310 — адрес задан нами
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", "site-check")
        if token:
            req.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(req, timeout=90) as r:  # noqa: S310
                raw, status, headers = r.read(), r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            raw, status, headers = e.read(), e.code, dict(e.headers or {})
        except (urllib.error.URLError, OSError) as e:
            return 0, str(e), {}
        try:
            return status, json.loads(raw), {k.lower(): v for k, v in headers.items()}
        except ValueError:
            return status, raw.decode("utf-8", errors="replace"), {k.lower(): v for k, v in headers.items()}

    def ok(self, good: bool, title: str, note: str = "") -> bool:
        self.done += 1
        self.failed += 0 if good else 1
        print(f"  {'ок ' if good else 'НЕТ'}  {title}{'' if good or not note else ': ' + note}", flush=True)
        return good


def guest(s: Site) -> dict[str, Any] | None:
    status, body, _ = s.call("POST", "/bank/api/v1/auth/guest-login", {})
    return body if status == 200 and isinstance(body, dict) else None


def check_pages(s: Site) -> None:
    status, body, _ = s.call("GET", "/healthz")
    s.ok(status == 200 and isinstance(body, dict) and body.get("status") == "ok", "сервисы живы", f"{status} {body}")
    status, body, headers = s.call("GET", "/")
    s.ok(status == 200 and isinstance(body, str) and "<html" in body.lower(), "главная страница", str(status))
    csp = headers.get("content-security-policy", "")
    s.ok("script-src 'self'" in csp and "unsafe-eval" not in csp, "заголовки безопасности", "нет CSP")
    s.ok("noindex" in headers.get("x-robots-tag", ""), "поисковикам закрыто", "нет x-robots-tag")
    status, body, _ = s.call("GET", "/_serve/config")
    s.ok(status == 200 and isinstance(body, dict) and body.get("public") is True, "публичный режим включён", str(body))


def check_closed(s: Site) -> None:
    for method, path in (
        ("POST", "/bank/api/v1/auth/demo-login"),
        ("GET", "/bank/api/_service/state"),
        ("POST", "/bank/api/v1/../_service/reset"),
        ("POST", "/bank/api/%5Fservice/faults"),
        ("GET", "/agent/api/_service/assistant"),
        ("GET", "/agent/api/openapi.json"),
        ("GET", "/bank-b/api/docs"),
    ):
        status, _, _ = s.call(method, path, {} if method == "POST" else None)
        s.ok(status in (400, 404), f"закрыто: {method} {path}", f"ответ {status}")


def guests_closed(s: Site) -> bool:
    _, body, _ = s.call("GET", "/bank/api/v1/auth/options")
    return isinstance(body, dict) and (body.get("guest") or {}).get("open") is False


def check_closed_guests(s: Site) -> None:
    """Вход гостей выключен человеком: новых не пускает ни один банк, экран честно говорит «Тестирование закрыто»."""
    print("  гости выключены — путь гостя не проходим, проверяем, что закрыто")
    for bank in ("bank", "bank-b"):
        status, body, _ = s.call("POST", f"/{bank}/api/v1/auth/guest-login", {})
        code = (body.get("error") or {}).get("code") if isinstance(body, dict) else ""
        good = status in (403, 404) and code in ("GUESTS_CLOSED", "NOT_FOUND")
        s.ok(good, f"гостя не пускает: {bank}", f"{status} {code}")
    status, body, _ = s.call("GET", "/bank/api/v1/auth/options")
    s.ok(status == 200 and body.get("password") in (True, False), "вход клиента по паролю на месте", str(status))
    secret = os.environ.get("HW_CHECK_CLIENT_PASSWORD", "")
    if secret:
        status, got, _ = s.call("POST", "/bank/api/v1/auth/password-login", {"login": "main", "password": secret})
        token = got.get("access_token") if isinstance(got, dict) else None
        s.ok(status == 200 and bool(token), "клиент входит по паролю", f"ответ {status}")
        status, a, _ = s.call("POST", "/agent/api/v1/chat", {"message": SAY_BALANCE}, token)
        s.ok(status == 200 and "BYN" in str(a.get("summary")), "помощник отвечает клиенту", f"ответ {status}")


def check_switch(s: Site) -> None:
    """Выключатель гостей из пульта: закрыли — вошедшие вышли и новых не пускает, открыли — снова пускает."""
    secret = os.environ.get("HW_CHECK_STAFF_PASSWORD", "")
    if not secret or guests_closed(s):
        return
    _, got, _ = s.call("POST", "/agent/api/v1/admin/login", {"staff_id": "st_admin", "password": secret})
    desk = got.get("token") if isinstance(got, dict) else None
    inside = guest(s) or {}
    token = inside.get("access_token")
    s.call("POST", "/agent/api/v1/chat", {"message": SAY_BALANCE}, token)
    status, off, _ = s.call("POST", "/agent/api/v1/admin/guests/entry", {"open": False}, desk)
    s.ok(status == 200 and off.get("open") is False and off.get("out", 0) >= 1, "пульт закрыл вход гостей", f"{status}")
    status, _, _ = s.call("GET", "/bank/api/v1/accounts", None, token)
    s.ok(status in (401, 403), "вошедший гость вышел из банка", f"ответ {status}")
    status, _, _ = s.call("POST", "/agent/api/v1/chat", {"message": SAY_BALANCE}, token)
    s.ok(status == 401, "вошедший гость вышел из разговора", f"ответ {status}")
    check_closed_guests(s)
    status, on, _ = s.call("POST", "/agent/api/v1/admin/guests/entry", {"open": True}, desk)
    s.ok(status == 200 and on.get("open") is True, "пульт открыл вход гостей", f"{status}")
    s.ok(guest(s) is not None, "гость снова входит", "не пустили")


def check_guest(s: Site) -> None:
    if guests_closed(s):
        check_closed_guests(s)
        return
    one = guest(s)
    if not s.ok(one is not None, "вход гостем", "не пустили"):
        return
    assert one is not None
    access, sign, phone = one["access_token"], one["sign_token"], one["phone_token"]
    status, a, _ = s.call("POST", "/agent/api/v1/chat", {"message": SAY_BALANCE}, access)
    summary = a.get("summary", "") if isinstance(a, dict) else str(a)[:120]
    s.ok(status == 200 and "BYN" in summary, "«сколько денег на счёте»", summary.replace("\n", " ")[:110])
    time.sleep(2.2)
    status, a, _ = s.call("POST", "/agent/api/v1/chat", {"message": SAY_PAY}, access)
    pending = (a.get("pending_action") or {}) if isinstance(a, dict) else {}
    doc, print_ = pending.get("document_id"), pending.get("fingerprint")
    if not s.ok(status == 200 and bool(doc) and bool(print_), "«заплати Ковалёву 800 за аренду» — карточка",
                f"{status} {a.get('summary', a) if isinstance(a, dict) else a}"[:160]):  # fmt: skip
        return
    trace = a["trace_id"]
    status, body, _ = s.call("POST", f"/agent/api/v1/confirm/{doc}/code", {"fingerprint": print_}, access)
    s.ok(status in (401, 403), "пропуском чтения код не запросить", f"ответ {status}")
    status, ch, _ = s.call("POST", f"/agent/api/v1/confirm/{doc}/code", {"fingerprint": print_}, sign)
    challenge = ch.get("challenge_id") if isinstance(ch, dict) else None
    s.ok(status == 200 and bool(challenge) and "code" not in ch, "запрос кода подписи", f"ответ {status}")
    status, inbox, _ = s.call("GET", "/bank/api/v1/phone/messages", None, phone)
    mine = [m for m in (inbox.get("items", []) if isinstance(inbox, dict) else []) if m.get("document_id") == doc]
    code = mine[-1].get("code") if mine else None
    if not s.ok(bool(code), "код пришёл в окно «телефон»", f"ответ {status}"):
        return
    two = guest(s)
    if s.ok(two is not None, "второй гость", "не пустили"):
        assert two is not None
        s.ok(two["client"]["id"] != one["client"]["id"], "у второго гостя свой клиент", two["client"]["id"])
        for path in (f"/bank/api/v1/documents/{doc}", f"/agent/api/v1/traces/{trace}",
                     f"/agent/api/v1/confirm/{doc}/status", f"/agent/api/v1/chat/turns/{trace}"):  # fmt: skip
            token = two["sign_token"] if "/confirm/" in path else two["access_token"]
            status, _, _ = s.call("GET", path, None, token)
            s.ok(status in (401, 403, 404), f"чужое второму гостю закрыто: {path.split('/v1/')[1].split('/')[0]}",
                 f"ответ {status}")  # fmt: skip
        stolen = {"fingerprint": print_, "challenge_id": challenge, "code": code}
        status, _, _ = s.call("POST", f"/agent/api/v1/confirm/{doc}/sign", stolen, two["sign_token"])
        s.ok(status in (401, 403, 404), "второй гость чужой платёж не подпишет", f"ответ {status}")
        s.call("POST", "/bank/api/v1/auth/logout", {}, two["access_token"])
    body = {"fingerprint": print_, "challenge_id": challenge, "code": code}
    status, signed, _ = s.call("POST", f"/agent/api/v1/confirm/{doc}/sign", body, sign)
    s.ok(status == 200, "подпись кодом из «телефона»", f"ответ {status}")
    final = signed.get("status") if isinstance(signed, dict) else "?"
    deadline = time.monotonic() + 30
    while final not in ("EXECUTED", "REJECTED") and time.monotonic() < deadline:
        time.sleep(1)
        _, st, _ = s.call("GET", f"/agent/api/v1/confirm/{doc}/status", None, sign)
        final = st.get("status", "?") if isinstance(st, dict) else "?"
    s.ok(final == "EXECUTED", "документ исполнен", str(final))
    status, events, _ = s.call("GET", f"/agent/api/v1/traces/{trace}", None, access)
    n = len(events if isinstance(events, list) else events.get("items", []) if isinstance(events, dict) else [])
    s.ok(status == 200 and n > 2, "журнал запроса", f"ответ {status}, записей {n}")
    status, rep, _ = s.call("GET", "/agent/api/v1/journal/verify", None, access)
    s.ok(status == 200 and isinstance(rep, dict) and rep.get("ok") is True, "целостность журнала",
         f"{status} {str(rep)[:120]}")  # fmt: skip
    status, _, _ = s.call("POST", "/agent/api/v1/operations/get_balances", {"arguments": {}}, access)
    s.ok(status == 404, "вход для других ИИ закрыт", f"ответ {status}")
    for token, who in ((access, "гостя"), (sign, "подписи гостя")):
        status, _, _ = s.call("GET", "/agent/api/v1/admin/header", None, token)
        s.ok(status in (401, 404), f"пропуск {who} не открывает пульт", f"ответ {status}")
    s.call("POST", "/bank/api/v1/auth/logout", {}, access)
    status, _, _ = s.call("GET", "/bank/api/v1/accounts", None, access)
    s.ok(status in (401, 403), "после выхода пропуск гостя не действует", f"ответ {status}")


def check_staff(s: Site) -> None:
    status, body, _ = s.call("GET", "/agent/api/v1/admin/staff")
    if status == 404:
        s.ok(True, "вход сотрудников закрыт: пароли не заданы")
        return
    people = body.get("items", []) if isinstance(body, dict) else []
    asks = isinstance(body, dict) and body.get("password") is True
    s.ok(status == 200 and asks and bool(people), "вход сотрудника — по паролю", f"{status} {str(body)[:100]}")
    if not people:
        return
    who = next((p["id"] for p in people if p.get("role") == "admin"), people[0]["id"])
    status, _, _ = s.call("POST", "/agent/api/v1/admin/login", {"staff_id": who})
    s.ok(status in (401, 403, 429), "без пароля сотрудника не пускает", f"ответ {status}")
    secret = os.environ.get("HW_CHECK_STAFF_PASSWORD", "")
    if secret:
        status, got, _ = s.call("POST", "/agent/api/v1/admin/login", {"staff_id": who, "password": secret})
        token = got.get("token") if isinstance(got, dict) else None
        s.ok(status == 200 and bool(token), "вход сотрудника с паролем", f"ответ {status}")
        status, _, _ = s.call("GET", "/agent/api/v1/admin/overview", None, token)
        s.ok(status == 200, "«Обзор» пульта", f"ответ {status}")
        status, _, _ = s.call("GET", "/bank/api/v1/accounts", None, token)
        s.ok(status in (401, 403), "пропуск сотрудника не открывает банк", f"ответ {status}")


def check(base: str) -> int:
    s = Site(base)
    print(f"Проверка сайта {s.base}")
    check_pages(s)
    check_closed(s)
    check_guest(s)
    check_staff(s)
    check_switch(s)
    print(f"Проверок {s.done}, не прошло {s.failed}")
    print("SITE=OK" if not s.failed else "SITE=FAIL")
    return 0 if not s.failed else 1


def free_base() -> int:
    """Шесть свободных портов подряд на этом компьютере (порты человека 8100–8103 не трогаем)."""
    for base in range(8300, 8900, 10):
        try:
            for port in range(base, base + 6):
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", port))
            return base
        except OSError:
            continue
    raise RuntimeError("нет свободных портов")


def run_local(root: Path = ROOT) -> int:
    """Тот же сайт одним процессом здесь: без настоящей модели и бота, пароли — случайные на этот запуск."""
    import secrets
    import tempfile

    base = free_base()
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache", ignore_cleanup_errors=True) as tmp:
        password = secrets.token_urlsafe(12)
        env = hw.base_env(
            {
                "HW_PORT_BASE": str(base), "PORT": str(base + 5), "HW_DATA_DIR": tmp, "HW_PUBLIC": "1",
                "HW_PROFILE": "public", "AGENT_LLM_PROVIDER": "stub", "AGENT_CLAUDE_API_KEY": "",
                "HW_TELEGRAM_TOKEN": "", "HW_TELEGRAM_BOT": "0", "HW_PASSWORD_CLIENT": secrets.token_urlsafe(12),
                "HW_PASSWORD_ADMIN": password, "HW_WEB_URL": f"http://127.0.0.1:{base + 5}",
                "HW_PUBLIC_GUEST_LOGINS_PER_HOUR": "50", "HW_GUESTS_OPEN": "1",
            }
        )  # fmt: skip
        log_path = ROOT / ".cache" / "site-local.log"
        python, _ = hw.tools_python()
        with open(log_path, "wb") as log:
            proc = subprocess.Popen([python, "-m", "apps.site"], cwd=str(root), env=env, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, **hw.group_kwargs())  # fmt: skip
            try:
                address = f"http://127.0.0.1:{base + 5}"
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline and proc.poll() is None:
                    if Site(address).call("GET", "/healthz")[0] == 200:
                        break
                    time.sleep(0.5)
                os.environ["HW_CHECK_STAFF_PASSWORD"] = password
                code = check(address)
            finally:
                os.environ.pop("HW_CHECK_STAFF_PASSWORD", None)
                hw.kill_tree(proc)
        if code:
            print(hw.tail(log_path.read_text(encoding="utf-8", errors="replace"), 20))
        return code


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Проверка сайта снаружи")
    parser.add_argument("address", nargs="?", help="адрес сайта; по умолчанию — из deploy/site.json")
    parser.add_argument("--local", action="store_true", help="поднять сайт здесь одним процессом и проверить его")
    args = parser.parse_args(argv)
    if args.local:
        return run_local()
    address = args.address or json.loads((ROOT / "deploy" / "site.json").read_text(encoding="utf-8"))["address"]
    return check(address)


if __name__ == "__main__":
    sys.exit(main())

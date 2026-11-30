"""Проверка сборки для показа: поднять всё, пройти проверочные запросы, погасить за собой, напечатать итог.

    .venv/Scripts/python.exe scripts/release_check.py               # на портах devops (8260…), модель — заглушка
    .venv/Scripts/python.exe scripts/release_check.py --role tester # на портах другой роли
    .venv/Scripts/python.exe scripts/release_check.py --strict      # нет банка, помощника или интерфейса — ошибка
    .venv/Scripts/python.exe scripts/release_check.py --public      # режим «попробуйте сами» (BACKLOG 4.8)
    .venv/Scripts/python.exe scripts/release_check.py --browser     # плюс браузерный тест публичной сборки (15 минут)

Что проверяется:
1. Интерфейс собирается (npm run build), в сборке нет ключей.
2. Данные роли сбрасываются к исходным; сервисы поднимаются на свободных портах роли, данные — в data/<роль>/,
   профиль роли — значит, модель только заглушка (Р-42).
3. GET /health каждого сервиса.
4. Один адрес: главная страница отдаётся, /bank/api/health и /agent/api/health доходят до сервисов,
   а служебные точки (/bank/api/_service/*) снаружи закрыты — пульт выключен, как в «попробуйте сами».
5. Чат на заглушке через единый адрес: вход «Войти как демо-ИП» (три пропуска) → «Сколько у меня денег?»;
   тот же вопрос потоком SSE — события приходят по кускам, а не одним куском в конце.
6. Сквозной путь: «Заплати Ковалёву 800 за аренду» → черновик → карточка из банка с тем же отпечатком →
   запрос кода с sign_token → код из «телефона» с phone_token → подпись → статус «исполнен»;
   в журнале помощника у вызовов модели — заглушка.
7. После остановки не осталось ни одного процесса и порты свободны.

Чего ещё нет в проекте, проверка пропускает с пометкой (с --strict — ошибка). Последняя строка — RELEASE=OK|FAIL.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check  # noqa: E402
import dev  # noqa: E402
import hwcommon as hw  # noqa: E402
import reset_demo  # noqa: E402

ROOT = hw.ROOT
CHAT_QUESTION = "Сколько у меня денег?"
PAY_PHRASE = "Заплати Ковалёву 800 за аренду"  # work/DEMO.md, строка 1
AGENT_KINDS = {"answer", "clarification", "confirmation_required", "error", "refusal"}
STATUS_WAIT_S = 40  # сколько ждать «исполнен» после подписи


@dataclass
class Report:
    strict: bool
    lines: list[tuple[str, str, str]] = field(default_factory=list)

    def add(self, status: str, name: str, note: str = "") -> None:
        self.lines.append((status, name, note))
        badge = {"OK": "[ OK ]", "FAIL": "[FAIL]", "SKIP": "[SKIP]"}[status]
        print(f"{badge} {name}" + (f" — {note}" if note else ""), flush=True)

    def missing(self, name: str, note: str) -> None:
        self.add("FAIL" if self.strict else "SKIP", name, note)

    @property
    def ok(self) -> bool:
        return all(status != "FAIL" for status, _, _ in self.lines)


def http_json(method: str, url: str, body: dict | None = None, token: str | None = None, timeout: float = 30):
    """(код, тело как JSON или текст). Сетевые ошибки — (None, текст ошибки)."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)  # noqa: S310 — только свои локальные адреса
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    req.add_header("X-Channel", "web")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, OSError) as exc:
        return None, str(exc)
    text = raw.decode("utf-8", errors="replace")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def sse_stream(front: str, path: str, body: dict, token: str, timeout: float = 60) -> tuple[list[str], int, str]:
    """(события по порядку, сколько кусков пришло по сети, что не так).

    Куски считаются по частям chunked-ответа: прокси, который копит ответ, отдал бы его одним куском в конце.
    """
    parts = urllib.parse.urlsplit(front)
    conn = http.client.HTTPConnection(parts.hostname or "127.0.0.1", parts.port, timeout=timeout)
    events: list[str] = []
    chunks = 0
    try:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {token}",
        }
        conn.request("POST", path, body=payload, headers=headers)
        resp = conn.getresponse()
        if resp.status != 200:
            return events, chunks, f"ответ {resp.status}"
        ctype = resp.getheader("Content-Type", "")
        if not ctype.startswith("text/event-stream"):
            return events, chunks, f"ответ не поток SSE: {ctype or 'без типа'}"
        buf = b""
        while True:
            data = resp.read1(65536)
            if not data:
                break
            chunks += 1
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("event:"):
                    events.append(line[len("event:") :].strip())
            if events and events[-1] in ("answer", "error"):
                break
    except (OSError, http.client.HTTPException) as exc:
        return events, chunks, str(exc)
    finally:
        conn.close()
    return events, chunks, ""


def check_login(report: Report, front: str) -> dict[str, str] | None:
    """Вход кнопкой «Войти как демо-ИП» через единый адрес. Возвращает три пропуска."""
    status, login = http_json("POST", f"{front}/bank/api/v1/auth/demo-login", {"profile": "main"})
    tokens = login if status == 200 and isinstance(login, dict) else {}
    if not all(tokens.get(k) for k in ("access_token", "sign_token", "phone_token")):
        report.add("FAIL", "вход «демо-ИП» через /bank/api", f"ответ {status}: {str(login)[:200]}")
        return None
    report.add("OK", "вход «демо-ИП» через /bank/api", "получены три пропуска: чтение, подпись, телефон")
    status, accounts = http_json("GET", f"{front}/bank/api/v1/accounts", token=tokens["access_token"])
    items = accounts.get("items") if status == 200 and isinstance(accounts, dict) else None
    if isinstance(items, list) and items:
        report.add("OK", "счета через /bank/api", f"счетов: {len(items)}")
    else:
        report.add("FAIL", "счета через /bank/api", f"ответ {status}: {str(accounts)[:200]}")
    return tokens


def chat(report: Report, front: str, token: str, message: str, session_id: str | None = None) -> dict | None:
    started = time.monotonic()
    body = {"message": message} | ({"session_id": session_id} if session_id else {})
    status, answer = http_json("POST", f"{front}/agent/api/v1/chat", body, token, timeout=90)
    took = time.monotonic() - started
    if status != 200 or not isinstance(answer, dict) or answer.get("kind") not in AGENT_KINDS:
        report.add("FAIL", f"чат: «{message}»", f"ответ {status}: {str(answer)[:300]}")
        return None
    kind = answer.get("kind")
    summary = " ".join(str(answer.get("summary") or "").split())[:110]  # итог бывает в несколько строк
    note = f"kind={kind}, {took:.1f} с" + (f": {summary}" if summary else "")
    report.add("FAIL" if kind == "error" else "OK", f"чат: «{message}»", note)
    return answer


def check_chat(report: Report, front: str, tokens: dict[str, str]) -> None:
    answer = chat(report, front, tokens["access_token"], CHAT_QUESTION)
    events, chunks, why = sse_stream(front, "/agent/api/v1/chat/stream", {"message": CHAT_QUESTION},
                                     tokens["access_token"])  # fmt: skip
    if why or "answer" not in events:
        report.add("FAIL", "чат потоком SSE", why or f"нет события answer, пришло: {events}")
    elif chunks < 2:
        report.add("FAIL", "чат потоком SSE", f"всё пришло одним куском — прокси копит ответ: {events}")
    else:
        report.add("OK", "чат потоком SSE", f"{' → '.join(dict.fromkeys(events))}; кусков по сети: {chunks}")
    if answer:
        check_payment(report, front, tokens, answer.get("session_id"))


def check_payment(report: Report, front: str, tokens: dict[str, str], session_id: str | None) -> None:
    """Сквозной путь по одному адресу: черновик → карточка из банка → код в «телефон» → подпись → «исполнен»."""
    access, sign, phone = tokens["access_token"], tokens["sign_token"], tokens["phone_token"]
    answer = chat(report, front, access, PAY_PHRASE, session_id)
    pending = (answer or {}).get("pending_action") or {}
    doc_id, fingerprint = pending.get("document_id"), pending.get("fingerprint")
    if not answer or answer.get("kind") != "confirmation_required" or not doc_id or not fingerprint:
        kind = (answer or {}).get("kind")
        report.add("FAIL", "сквозной путь: черновик", f"ждали confirmation_required с черновиком, пришло kind={kind}")
        return
    report.add("OK", "сквозной путь: черновик", f"документ № {pending.get('document_number', '?')}")

    status, doc = http_json("GET", f"{front}/bank/api/v1/documents/{doc_id}", token=access)
    if status != 200 or not isinstance(doc, dict) or doc.get("fingerprint") != fingerprint:
        report.add("FAIL", "сквозной путь: карточка из банка", f"ответ {status}, отпечаток не совпал или нет документа")
        return
    amount = doc.get("amount")
    report.add(
        "OK", "сквозной путь: карточка из банка", f"сумма {amount}, статус {doc.get('status')}, отпечаток совпал"
    )

    status, challenge = http_json("POST", f"{front}/agent/api/v1/confirm/{doc_id}/code", {"fingerprint": fingerprint},
                                  sign)  # fmt: skip
    challenge_id = challenge.get("challenge_id") if status == 200 and isinstance(challenge, dict) else None
    if not challenge_id or "code" in challenge:
        report.add("FAIL", "сквозной путь: запрос кода (sign_token)", f"ответ {status}: {str(challenge)[:200]}")
        return
    report.add("OK", "сквозной путь: запрос кода (sign_token)", "кода в ответе нет — он ушёл в «телефон»")

    status, inbox = http_json("GET", f"{front}/bank/api/v1/phone/messages", token=phone)
    items = inbox.get("items") if status == 200 and isinstance(inbox, dict) else []
    mine = [m for m in items or [] if isinstance(m, dict) and m.get("document_id") == doc_id]
    code = None
    if mine:
        code = mine[-1].get("code") or next(iter(re.findall(r"\b\d{6}\b", str(mine[-1].get("text", "")))), None)
    if not code:
        report.add("FAIL", "сквозной путь: код из «телефона» (phone_token)", f"ответ {status}, сообщения нет")
        return
    report.add("OK", "сквозной путь: код из «телефона» (phone_token)", "код пришёл")

    body = {"fingerprint": fingerprint, "challenge_id": challenge_id, "code": code}
    status, signed = http_json("POST", f"{front}/agent/api/v1/confirm/{doc_id}/sign", body, sign)
    if status != 200 or not isinstance(signed, dict):
        report.add("FAIL", "сквозной путь: подпись", f"ответ {status}: {str(signed)[:200]}")
        return
    report.add("OK", "сквозной путь: подпись", f"статус {signed.get('status')}")

    seen: list[str] = [str(signed.get("status"))]
    deadline = time.monotonic() + STATUS_WAIT_S
    final = seen[-1]
    while final not in ("EXECUTED", "REJECTED") and time.monotonic() < deadline:
        time.sleep(0.5)
        status, doc = http_json("GET", f"{front}/agent/api/v1/confirm/{doc_id}/status", token=sign)
        if status == 200 and isinstance(doc, dict):
            final = str(doc.get("status"))
            if final != seen[-1]:
                seen.append(final)
    path = " → ".join(seen)
    report.add("OK" if final == "EXECUTED" else "FAIL", "сквозной путь: статус «исполнен»", path)

    status, passport = http_json("GET", f"{front}/agent/api/v1/documents/{doc_id}/passport", token=access)
    if status == 200 and isinstance(passport, dict):
        method = (passport.get("confirmation") or {}).get("method")
        clean = "Ковалёв" not in json.dumps(passport, ensure_ascii=False)
        good = passport.get("status") == "EXECUTED" and method == "code" and clean
        note = f"статус {passport.get('status')}, подтверждение: {method}, имён нет: {'да' if clean else 'НЕТ'}"
        report.add("OK" if good else "FAIL", "паспорт платежа через /agent/api", note)
    else:
        report.add("FAIL", "паспорт платежа через /agent/api", f"ответ {status}")
    trace_id = answer.get("trace_id")
    status, why = http_json("GET", f"{front}/agent/api/v1/traces/{trace_id}?level=1", token=access)
    line = why.get("line") if status == 200 and isinstance(why, dict) else None
    report.add("OK" if line else "FAIL", "«Почему так?» — коротко", str(line or f"ответ {status}")[:150])
    status, events = http_json("GET", f"{front}/agent/api/v1/traces/{trace_id}", token=access)
    events = events.get("items", []) if isinstance(events, dict) else events
    models = sorted({str(e.get("model")) for e in events or [] if isinstance(e, dict) and e.get("event") == "llm_call"})
    stub_only = bool(models) and all("stub" in m.lower() for m in models)
    report.add("OK" if stub_only else "FAIL", "в журнале модель — заглушка (Р-42)",
               f"model: {', '.join(models) or 'событий llm_call нет'}")  # fmt: skip


def probe_all(
    report: Report, units: list[dev.Unit], by_name: dict[str, dev.Unit], profile: hw.Profile, public: bool = False
) -> None:
    for unit in units:
        if unit.name == "web":
            continue
        status, body = http_json("GET", unit.url + "/health", timeout=10)
        good = status == 200 and isinstance(body, dict) and body.get("status") == "ok"
        report.add("OK" if good else "FAIL", f"/health: {unit.title}", "" if good else f"ответ {status}: {body}")

    front_unit = by_name.get("web")
    if front_unit is None:
        report.missing("один адрес", "интерфейса нет — проверять пересылку нечем")
        return
    front = front_unit.url
    status, body = http_json("GET", front + "/", timeout=10)
    page_ok = status == 200 and isinstance(body, str) and "<html" in body.lower()
    report.add("OK" if page_ok else "FAIL", f"главная страница {profile.web_url}", "" if page_ok else f"{status}")
    for prefix, name in (("/bank/api", "mockbank"), ("/agent/api", "agent")):
        if name not in by_name:
            continue
        status, body = http_json("GET", f"{front}{prefix}/health", timeout=10)
        good = status == 200 and isinstance(body, dict) and body.get("status") == "ok"
        report.add("OK" if good else "FAIL", f"пересылка {prefix}/health", "" if good else f"{status}: {body}")

    # Служебные точки снаружи закрыты (Р-37): сброс и пульт сбоев недоступны через публичный адрес.
    for path in ("/bank/api/_service/reset", "/bank/api/v1/../_service/faults", "/bank/api/%5Fservice/reset"):
        status, _ = http_json("POST", front + path, {}, timeout=10)
        report.add("OK" if status == 404 else "FAIL", f"снаружи закрыто: {path}", f"ответ {status}")

    if public:
        check_public(report, front, by_name)
        return
    if "mockbank" not in by_name:
        report.missing("вход и чат", "нет банка А")
        return
    tokens = check_login(report, front)
    if "agent" not in by_name:
        report.missing("чат на заглушке", "нет помощника")
    elif tokens:
        check_chat(report, front, tokens)


# Лимиты на время проверки «попробуйте сами»: маленькие, чтобы упереться в них за секунды.
PUBLIC_CHECK_ENV = {
    "HW_PROFILE": "public",
    "HW_PUBLIC": "1",
    "HW_PUBLIC_RATE_PER_MIN": "4",
    "HW_PUBLIC_CHAT_PER_DAY": "100",
    "HW_PUBLIC_MAX_MESSAGE": "500",
    "HW_PUBLIC_GUEST_LOGINS_PER_HOUR": "10",
    "HW_GUEST_LLM_REQUESTS": "1",
    "HW_GUEST_MAX": "10",
}


def guest_login(front: str) -> tuple[int | None, dict | None]:
    status, body = http_json("POST", f"{front}/bank/api/v1/auth/guest-login", {})
    return status, body if status == 200 and isinstance(body, dict) and body.get("access_token") else None


def check_public(report: Report, front: str, by_name: dict[str, dev.Unit]) -> None:
    """Режим «попробуйте сами» (4.8): закрытое снаружи, лимиты до модели, песочницы гостей, потолок гостя."""
    status, config = http_json("GET", f"{front}/_serve/config")
    is_public = status == 200 and isinstance(config, dict) and config.get("public") is True
    report.add("OK" if is_public else "FAIL", "режим «попробуйте сами» включён", f"/_serve/config → {config}")
    closed = [
        ("POST", "/bank/api/v1/auth/demo-login"),
        ("GET", "/admin/"),
        ("POST", "/agent/api/v1/admin/assistant/disable"),
        ("GET", "/bank/api/v1/admin/stats"),
    ]
    for method, path in closed:
        status, _ = http_json(method, front + path, {} if method == "POST" else None, timeout=10)
        report.add("OK" if status == 404 else "FAIL", f"снаружи закрыто: {path}", f"ответ {status}")

    long_text = "а" * 501
    status, body = http_json("POST", f"{front}/agent/api/v1/chat", {"message": long_text}, "probe-long")
    report.add("OK" if status == 413 else "FAIL", "длинное сообщение отклонено до модели", f"ответ {status}")
    codes = [http_json("POST", f"{front}/agent/api/v1/chat", {"message": "x"}, "probe-rate")[0] for _ in range(5)]
    report.add("OK" if codes[-1] == 429 else "FAIL", "частота сообщений ограничена до модели", f"ответы {codes}")

    if "mockbank" not in by_name or "agent" not in by_name:
        report.missing("песочницы гостей", "нужны банк А и помощник")
        return
    status_a, guest_a = guest_login(front)
    status_b, guest_b = guest_login(front)
    if guest_a is None or guest_b is None:
        report.missing("песочницы гостей", f"guest-login ответил {status_a}/{status_b} — ждёт задачу dev-bank t8cbe")
        return
    report.add("OK", "вход «Попробовать как гость»", "два гостя — две песочницы")
    a, b = guest_a["access_token"], guest_b["access_token"]
    answer = chat(report, front, a, PAY_PHRASE)
    doc_id = ((answer or {}).get("pending_action") or {}).get("document_id")
    if not doc_id:
        report.add("FAIL", "гость А: черновик", f"kind={(answer or {}).get('kind')}")
        return
    seen_by_b = [
        http_json("GET", f"{front}/bank/api/v1/documents/{doc_id}", token=b)[0],
        http_json("GET", f"{front}/agent/api/v1/documents/{doc_id}/passport", token=b)[0],
    ]
    own = http_json("GET", f"{front}/bank/api/v1/documents/{doc_id}", token=a)[0]
    isolated = own == 200 and all(code == 404 for code in seen_by_b)
    report.add("OK" if isolated else "FAIL", "гости не видят данные друг друга",
               f"гость А видит свой черновик: {own}; гость Б: {seen_by_b}")  # fmt: skip
    second = chat(report, front, a, CHAT_QUESTION)
    reason = (second or {}).get("summary_reason")
    if reason == "guest_budget":
        report.add("OK", "потолок гостя переводит на заглушку", "summary_reason=guest_budget")
    else:
        report.missing("потолок гостя переводит на заглушку", f"summary_reason={reason} — ждёт задачу dev-agent t7053")


def browser_check(report: Report) -> None:
    """Публичная сборка глазами гостя (apps/web/e2e/site): кнопки под ответами, разговор, подпись, списки, печать."""
    npm = shutil.which("npm")
    web = ROOT / "apps" / "web"
    if npm is None or not (web / "node_modules").is_dir():
        report.missing("публичная сборка в браузере", "нет npm или node_modules: py scripts/setup.py")
        return
    env = hw.base_env({"HW_SITE_DIST": str(web / "dist")})
    res = hw.run_capture([npm, "run", "test:site"], cwd=web, env=env, timeout=3600)
    said = [line.strip() for line in res.output.splitlines() if re.match(r"\s*\d+ (?:passed|failed)", line)]
    note = "; ".join(said[-2:]) or hw.tail(res.output, 3)
    report.add("OK" if res.code == 0 else "FAIL", "публичная сборка в браузере", note)


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Проверка сборки для показа")
    parser.add_argument("--role", default="devops", help="на чьих портах проверять (по умолчанию devops)")
    parser.add_argument("--port-base", type=int, help="своя база портов вместо базы роли")
    parser.add_argument("--strict", action="store_true", help="отсутствие банка, помощника или интерфейса — ошибка")
    parser.add_argument("--public", action="store_true", help="проверить режим «попробуйте сами» (BACKLOG 4.8)")
    parser.add_argument("--browser", action="store_true", help="плюс браузерный тест публичной сборки глазами гостя")
    args = parser.parse_args(argv)
    report = Report(strict=args.strict)

    try:
        profile = hw.profile_for_base(args.port_base) if args.port_base else hw.current_profile(args.role)
    except ValueError as exc:
        print(exc)
        print("RELEASE=FAIL")
        return 2
    python, has_venv = hw.tools_python()
    print(f"== Проверка сборки для показа: порты {profile.port_base}…, интерфейс {profile.web_port} ==")
    if not has_venv:
        report.add("FAIL", "окружение", "нет .venv — выполните py scripts/setup.py")
        print("RELEASE=FAIL")
        return 1

    env = dev.service_env(profile, stub=True, console=False)  # как в «попробуйте сами»: пульт выключен
    if args.public:
        env.update(PUBLIC_CHECK_ENV)  # профиль public, но модель — заглушка: AGENT_LLM_PROVIDER=stub уже стоит
        print("Режим «попробуйте сами»: профиль public, модель — заглушка, лимиты маленькие на время проверки.")
    units: list[dev.Unit] = []
    by_name: dict[str, dev.Unit] = {}
    for svc in hw.SERVICES:
        item = dev.python_unit(svc, profile, python)
        if isinstance(item, dev.Unit):
            units.append(item)
            by_name[svc.name] = item
        elif svc.name in ("mockbank", "agent"):
            report.missing(f"сервис: {svc.title}", item.why)
        else:
            report.add("SKIP", f"сервис: {svc.title}", item.why)

    # 1. Сборка интерфейса
    web = dev.web_unit(profile, python, "release")
    if isinstance(web, dev.Unit):
        built, note = dev.ensure_build(env, force=True)
        report.add("FAIL" if not built or "не прошла" in note else "OK", "сборка интерфейса", note)
        if built:  # даже на прошлой сборке проверяем остальную цепочку: так видно больше
            _, leaks = check.find_secrets(ROOT / "apps" / "web" / "dist")
            report.add("FAIL" if leaks else "OK", "в сборке нет ключей", "; ".join(leaks[:5]))
            units.append(web)
            by_name["web"] = web
    else:
        report.missing("сборка интерфейса", web.why)

    if not units:
        report.missing("запуск", "запускать пока нечего")
        print("RELEASE=OK" if report.ok else "RELEASE=FAIL")
        return 0 if report.ok else 1

    busy = dev.busy_ports(units)
    if busy:
        ports = ", ".join(f"{u.port} ({u.title})" for u in busy)
        report.add("FAIL", "свободные порты", f"заняты: {ports}. Остался прошлый запуск этой роли?")
        print("RELEASE=FAIL")
        return 1

    # Свежие данные: сквозной путь опирается на исходные остатки и контрагентов из сида.
    print("Сбрасываю данные проверки…", flush=True)
    reset_done, reset_failed = reset_demo.run_reset(profile)
    report.add("FAIL" if reset_failed else "OK", f"сброс данных {hw.rel(profile.data_dir)}", f"сброшено: {reset_done}")

    # 2–5. Запуск и проверочные запросы
    try:
        for unit in units:
            dev.start(unit, env, profile.logs_dir / "release-check")
        failed = dev.wait_ready(units)
        for unit, why in failed:
            tail_text = dev.log_tail(unit, 15).replace("\n", "\n       ")
            report.add("FAIL", f"запуск: {unit.title}", f"{why}\n       {tail_text}")
        if not failed:
            report.add("OK", "запуск", ", ".join(f"{u.title} :{u.port}" for u in units))
            probe_all(report, units, by_name, profile, public=args.public)
    finally:
        procs = [u.proc for u in units if u.proc is not None]
        dev.stop_all(units)
        alive = [p.pid for p in procs if p.poll() is None]
        still_busy = [u.port for u in units if hw.port_busy(u.port)]
        if alive or still_busy:
            report.add("FAIL", "всё остановлено", f"живы процессы {alive}, заняты порты {still_busy}")
        else:
            report.add("OK", "всё остановлено", "процессов не осталось, порты свободны")
        if args.browser:
            browser_check(report)
        print("RELEASE=OK" if report.ok else "RELEASE=FAIL")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())

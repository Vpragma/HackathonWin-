"""Проверка сборки для показа: поднять всё, пройти проверочные запросы, погасить за собой, напечатать итог.

    .venv/Scripts/python.exe scripts/release_check.py               # на портах devops (8260…), модель — заглушка
    .venv/Scripts/python.exe scripts/release_check.py --role tester # на портах другой роли
    .venv/Scripts/python.exe scripts/release_check.py --strict      # нет банка, помощника или интерфейса — ошибка

Что проверяется:
1. Интерфейс собирается (npm run build), в сборке нет ключей.
2. Сервисы поднимаются на свободных портах роли, данные — в data/<роль>/, модель — заглушка.
3. GET /health каждого сервиса.
4. Один адрес: главная страница отдаётся, /bank/api/health и /agent/api/health доходят до сервисов,
   а служебные точки (/bank/api/_service/*) снаружи закрыты — пульт выключен, как в «попробуйте сами».
5. Один запрос в чат на заглушке: вход «Войти как демо-ИП» → POST /agent/api/v1/chat → ответ помощника;
   тот же вопрос потоком SSE → событие answer.
6. После остановки не осталось ни одного процесса и порты свободны.

Чего ещё нет в проекте, проверка пропускает с пометкой (с --strict — ошибка). Последняя строка — RELEASE=OK|FAIL.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check  # noqa: E402
import dev  # noqa: E402
import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
CHAT_QUESTION = "Сколько у меня денег?"
AGENT_KINDS = {"answer", "clarification", "confirmation_required", "error", "refusal"}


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


def sse_events(url: str, body: dict, token: str, timeout: float = 60) -> tuple[list[str], str]:
    """Имена событий потока SSE по порядку и пояснение, если что-то не так."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")  # noqa: S310 — свой локальный адрес
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "text/event-stream")
    req.add_header("Authorization", f"Bearer {token}")
    events: list[str] = []
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            ctype = resp.headers.get("Content-Type", "")
            if not ctype.startswith("text/event-stream"):
                return events, f"ответ не поток SSE: {ctype or 'без типа'}"
            for raw in resp:
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("event:"):
                    events.append(line[len("event:") :].strip())
                    if events[-1] in ("answer", "error"):
                        break
    except urllib.error.HTTPError as exc:
        return events, f"ответ {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return events, str(exc)
    return events, ""


def check_login(report: Report, front: str) -> str | None:
    """Вход кнопкой «Войти как демо-ИП» через единый адрес. Возвращает пропуск access_token."""
    status, login = http_json("POST", f"{front}/bank/api/v1/auth/demo-login", {"profile": "main"})
    token = login.get("access_token") if status == 200 and isinstance(login, dict) else None
    if not token:
        report.add("FAIL", "вход «демо-ИП» через /bank/api", f"ответ {status}: {str(login)[:200]}")
        return None
    report.add("OK", "вход «демо-ИП» через /bank/api", "получен пропуск access_token")
    status, accounts = http_json("GET", f"{front}/bank/api/v1/accounts", token=token)
    items = accounts.get("items") if status == 200 and isinstance(accounts, dict) else None
    if isinstance(items, list) and items:
        report.add("OK", "счета через /bank/api", f"счетов: {len(items)}")
    else:
        report.add("FAIL", "счета через /bank/api", f"ответ {status}: {str(accounts)[:200]}")
    return token


def check_chat(report: Report, front: str, token: str) -> None:
    started = time.monotonic()
    status, answer = http_json("POST", f"{front}/agent/api/v1/chat", {"message": CHAT_QUESTION}, token, timeout=90)
    took = time.monotonic() - started
    if status != 200 or not isinstance(answer, dict) or answer.get("kind") not in AGENT_KINDS:
        report.add("FAIL", f"чат: «{CHAT_QUESTION}»", f"ответ {status}: {str(answer)[:300]}")
        return
    kind = answer.get("kind")
    summary = str(answer.get("summary") or "")[:120]
    note = f"kind={kind}, {took:.1f} с" + (f": {summary}" if summary else "")
    report.add("FAIL" if kind == "error" else "OK", f"чат: «{CHAT_QUESTION}»", note)

    events, why = sse_events(f"{front}/agent/api/v1/chat/stream", {"message": CHAT_QUESTION}, token)
    if why or "answer" not in events:
        report.add("FAIL", "чат потоком SSE", why or f"нет события answer, пришло: {events}")
    else:
        report.add("OK", "чат потоком SSE", " → ".join(dict.fromkeys(events)))


def probe_all(report: Report, units: list[dev.Unit], by_name: dict[str, dev.Unit], profile: hw.Profile) -> None:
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

    if "mockbank" not in by_name:
        report.missing("вход и чат", "нет банка А")
        return
    token = check_login(report, front)
    if "agent" not in by_name:
        report.missing("чат на заглушке", "нет помощника")
    elif token:
        check_chat(report, front, token)


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Проверка сборки для показа")
    parser.add_argument("--role", default="devops", help="на чьих портах проверять (по умолчанию devops)")
    parser.add_argument("--port-base", type=int, help="своя база портов вместо базы роли")
    parser.add_argument("--strict", action="store_true", help="отсутствие банка, помощника или интерфейса — ошибка")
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
            probe_all(report, units, by_name, profile)
    finally:
        procs = [u.proc for u in units if u.proc is not None]
        dev.stop_all(units)
        alive = [p.pid for p in procs if p.poll() is None]
        still_busy = [u.port for u in units if hw.port_busy(u.port)]
        if alive or still_busy:
            report.add("FAIL", "всё остановлено", f"живы процессы {alive}, заняты порты {still_busy}")
        else:
            report.add("OK", "всё остановлено", "процессов не осталось, порты свободны")
        print("RELEASE=OK" if report.ok else "RELEASE=FAIL")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())

"""Проверка сайта снаружи, как посетитель (docs/21, раздел 1.5).

    py scripts/site_check.py https://адрес            # сайт на сервере
    py scripts/site_check.py --local                  # тот же сайт одним процессом на этом компьютере, без модели
    py scripts/site_check.py … --strict               # разговор и кнопки (TALK) тоже решают, прошла ли проверка

Итог двумя строками: SITE — сайт, вход, подпись, границы (по ней решается выкладка); TALK — разговор, кнопки, ссылки
(круг живых проверяющих 30.11): что не прошло, видно строками «НЕТ», но выкладку правок оно не задерживает.

Что проходит: сервисы живы → вход гостем → «сколько денег на счёте» → «заплати … 800 за аренду» → подпись кодом из окна
«телефон» → документ исполнен, из «Ждут подписи» ушёл, паспорт собран → журнал запроса → целостность; разговор с
уточнением в три хода (ответ на вопрос не теряется), кнопки под ответом — обычным запросом и потоком, ссылка из ответа —
к тем же строкам (круг живых проверяющих 30.11); двое гостей не видят друг друга; служебное, пульт сбоев,
демо-вход и вход для других ИИ закрыты; вход сотрудника — только по паролю. С паролем сотрудника из переменной
окружения HW_CHECK_STAFF_PASSWORD (роль администратора) проверяется и «Обзор» пульта; пароль нигде не печатается.
Вход гостей выключен человеком («Тестирование закрыто») — это не ошибка: проверяется, что он и правда закрыт, а путь
гостя пропускается (с паролем клиента в HW_CHECK_CLIENT_PASSWORD — путь клиента).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
SAY_BALANCE = "сколько денег на счёте"
SAY_PAY = "заплати Ковалёву 800 за аренду"
GAP_S = 2.2  # предел гостя: не чаще одной реплики в две секунды
# Чем ответ на нажатую кнопку или на уточнение быть не может (work/human/2026-11-30-1830-testers-round1.md, А1–А2).
NONSENSE = ("Сообщение пустое или слишком длинное", "Ничего не нашёл по этому запросу", "Я помогаю с делами в банке",
            "Я спросил дважды", "Не нашёл контрагента", "Запрос не выполнен из-за сбоя")  # fmt: skip
PAYEES = ("Ковалёв", "Белмебельторг", "Савицк", "Связь-Онлайн", "ФСЗН")
WRITES = {"write", "other", "restart", "rephrase"}  # кнопка ничего не шлёт: человек пишет сам


class Site:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.failed = 0
        self.done = 0
        self.gap = GAP_S
        self.talk = False  # идут проверки разговора: их провалы считаются отдельно
        self.talk_done = 0
        self.talk_failed = 0

    def call(self, method: str, path: str, body: Any = None, token: str | None = None,
             head: dict[str, str] | None = None) -> tuple[int, Any, dict]:  # fmt: skip
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)  # noqa: S310 — адрес задан нами
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", "site-check")
        for name, value in (head or {}).items():
            req.add_header(name, value)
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
        if self.talk:
            self.talk_done += 1
            self.talk_failed += 0 if good else 1
        else:
            self.done += 1
            self.failed += 0 if good else 1
        print(f"  {'ок ' if good else 'НЕТ'}  {title}{'' if good or not note else ': ' + note}", flush=True)
        return good


def guest(s: Site) -> dict[str, Any] | None:
    status, body, _ = s.call("POST", "/bank/api/v1/auth/guest-login", {})
    return body if status == 200 and isinstance(body, dict) else None


def text_of(a: Any) -> str:
    """Всё, что помощник сказал: ответ, вопрос, ошибка и что дальше — одной строкой."""
    if not isinstance(a, dict):
        return str(a)[:200]
    error = a.get("error") or {}
    parts = [a.get("summary"), a.get("clarification_reason")]
    parts += [error.get("what"), error.get("why"), error.get("next_text")]
    view = a.get("view") or {}
    parts += [*(view.get("more_text") or []), *(i.get("title_text") for i in view.get("items") or [])]
    parts += [o.get("label") for o in a.get("options") or []]
    return " ".join(str(p) for p in parts if p).replace("\u00a0", " ").replace("\n", " ")


def say(s: Site, token: str, text: str, session: str | None = None, option: str | None = None) -> dict[str, Any]:
    time.sleep(s.gap)
    body: dict[str, Any] = {"message": text, "channel": "web"}
    if session:
        body["session_id"] = session
    if option:
        body["option_id"] = option
    status, a, _ = s.call("POST", "/agent/api/v1/chat", body, token)
    return a if isinstance(a, dict) else {"summary": f"ответ {status}: {str(a)[:120]}"}


def stream(s: Site, token: str, text: str, session: str, option: str) -> dict[str, Any]:
    """То же нажатие потоком — так его отправляет экран."""
    time.sleep(s.gap)
    body = {"message": text, "session_id": session, "option_id": option, "channel": "web"}
    _, raw, _ = s.call("POST", "/agent/api/v1/chat/stream", body, token)
    for block in str(raw).replace("\r", "").split("\n\n"):
        lines = block.split("\n")
        data = "".join(x[5:].strip() for x in lines if x.startswith("data:"))
        if "event: answer" in lines and data:
            return json.loads(data)
    return {"summary": f"потоком ответа нет: {str(raw)[:120]}"}


def sense(a: dict[str, Any]) -> str:
    """Что не так с ответом; пусто — ответ осмысленный."""
    said = text_of(a)
    if len(said) < 5 and not a.get("pending_action"):
        return "ответ пустой"
    return next((f"«{bad}»" for bad in NONSENSE if bad in said), "")


def buttons(a: dict[str, Any]) -> list[dict[str, Any]]:
    return [*(a.get("options") or []), *((a.get("error") or {}).get("next") or [])]


def amount_of(s: Site, token: str, a: dict[str, Any]) -> str:
    """Сумма документа из ответа — у банка, а не из слов помощника."""
    doc = (a.get("pending_action") or {}).get("document_id")
    _, body, _ = s.call("GET", f"/bank/api/v1/documents/{doc}", None, token) if doc else (0, {}, {})
    return str(body.get("amount") or "") if isinstance(body, dict) else ""


def check_talk(s: Site, token: str, who: str) -> None:
    """Разговор: ответ на вопрос продолжает то же дело, кнопка делает то, что на ней написано."""
    one = say(s, token, "Заплати Ковалёву")
    session = one.get("session_id")
    s.ok(one.get("kind") == "clarification", f"{who}: «Заплати Ковалёву» — вопрос о сумме", text_of(one)[:110])
    two = say(s, token, "100", session)
    s.ok(not sense(two), f"{who}: «100» — ответ на вопрос, а не новое дело", text_of(two)[:110])
    three = two if two.get("pending_action") else say(s, token, "за аренду", session)
    s.ok(amount_of(s, token, three) == "100.00", f"{who}: третий ход — карточка на 100,00 BYN", text_of(three)[:110])
    gone = say(s, token, "отмени его", session)
    s.ok("отмен" in text_of(gone).lower(), f"{who}: «отмени его» — черновик отменён", text_of(gone)[:110])

    one = say(s, token, "скинь мне денег")
    s.ok(one.get("kind") == "clarification", f"{who}: «скинь мне денег» — вопрос о сумме", text_of(one)[:110])
    two = say(s, token, "100", one.get("session_id"))
    s.ok(amount_of(s, token, two) == "100.00", f"{who}: «100» — карточка перевода себе", text_of(two)[:110])
    if two.get("pending_action"):
        say(s, token, "отмени его", one.get("session_id"))

    for phrase in ("Покажи реквизиты Ромашки", "Заплати Ковалёву 9000 за аренду", "Погаси кредит полностью"):
        first = say(s, token, phrase)
        for i, button in enumerate(buttons(first)):
            payload = button.get("payload") or {}
            if payload.get("action") in WRITES:
                continue
            label = str(button.get("label")).replace("\u00a0", " ")
            again = first if i == 0 else say(s, token, phrase)
            same = next((b for b in buttons(again) if b.get("label") == button.get("label")), None)
            if same is None:
                s.ok(False, f"{who}: кнопка «{label}» под «{phrase}»", f"во второй раз её нет: {text_of(again)[:90]}")
                continue
            send = stream if i % 2 else say
            got = send(s, token, str(same["label"]), str(again.get("session_id")), str(same["id"]))
            bad = sense(got)
            if not bad and label == "Показать список" and sum(n in text_of(got) for n in PAYEES) < 2:
                bad = "списка нет"
            s.ok(not bad, f"{who}: кнопка «{label}»{' потоком' if i % 2 else ''}", f"{bad}: {text_of(got)[:100]}")
            if got.get("pending_action"):
                say(s, token, "отмени его", str(got.get("session_id")))

    found = say(s, token, "Покажи поступления от Evolution с лета")
    link = str((found.get("view") or {}).get("link_url") or "")
    asked = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
    values = " ".join(v for vs in asked.values() for v in vs)
    what = f"{who}: ссылка «Выписка» из ответа ведёт к тем же строкам"
    s.ok("Evolution" in values, f"{what} (слово отбора)", link or "ссылки нет")
    days = re.findall(r"(\d{2})\.(\d{2})\.(\d{4})", text_of(found))[:2]
    same = len(days) == 2 and all(f"{y}-{m}-{d}" in values or f"{d}.{m}.{y}" in values for d, m, y in days)
    s.ok(same, f"{what} (период)", link or "ссылки нет")


def in_talk(s: Site, run: Callable[[], None]) -> None:
    s.talk = True
    try:
        run()
    finally:
        s.talk = False


def check_after_sign(s: Site, token: str, doc: str) -> None:
    """После подписи: документа нет среди ждущих подписи, паспорт собран и говорит о том же документе."""
    status, body, _ = s.call("GET", "/bank/api/v1/documents?limit=50", None, token)
    items = body.get("items", body) if isinstance(body, dict) else body
    waiting = [d for d in items if isinstance(d, dict) and d.get("status") in ("DRAFT", "AWAITING_SIGNATURE")]
    mine = next((d for d in items if isinstance(d, dict) and d.get("id") == doc), {})
    s.ok(status == 200 and all(d.get("id") != doc for d in waiting), "подписанного нет в «Ждут подписи»", f"{status}")
    s.ok(mine.get("status") == "EXECUTED", "в списке документов он исполнен", str(mine.get("status")))
    status, p, _ = s.call("GET", f"/agent/api/v1/documents/{doc}/passport", None, token)
    p = p if isinstance(p, dict) else {}
    s.ok(status == 200 and p.get("document_number") == mine.get("number"), "паспорт документа", f"ответ {status}")
    s.ok(bool(p.get("confirmation")) and p.get("status") == "EXECUTED", "в паспорте — кто и когда подписал, исполнен",
         str(p.get("status")))  # fmt: skip
    s.ok(bool(p.get("user_message")) and bool(p.get("steps")), "в паспорте — просьба человека и шаги", "пусто")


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


def check_tz(s: Site) -> None:
    """Оболочка банка из ТЗ (/tz): страница отдаётся, банк отвечает на выбор клиента, служебные точки закрыты."""
    status, body, _ = s.call("GET", "/tz")
    page = status == 200 and isinstance(body, str) and "<html" in body.lower()
    s.ok(page, "оболочка банка из ТЗ: страница", str(status))
    status, body, _ = s.call("GET", "/bank-tz/api/internal/v1/clients")
    listed = status == 200 and isinstance(body, list) and len(body) >= 1
    s.ok(listed, "оболочка банка из ТЗ: список клиентов", f"{status}")
    status, _, _ = s.call("POST", "/bank-tz/api/_service/reset", {})
    s.ok(status in (400, 404), "закрыто: POST /bank-tz/api/_service/reset", f"ответ {status}")
    if not listed:
        return
    # помощник в оболочке: вход клиентом, строка «Отвечает ИИ…», ответ с числом из банка, запрос помощника — в журнале
    status, entered, _ = s.call("POST", "/bank-tz/api/internal/v1/login", {"clientId": body[0]["id"]})
    token = entered.get("accessToken") if status == 200 and isinstance(entered, dict) else None
    if not s.ok(bool(token), "банк из ТЗ: вход клиентом", str(status)):
        return
    tz = {"X-Bank": "tz"}
    status, mode, _ = s.call("GET", "/agent/api/v1/assistant/mode", token=token, head=tz)
    line = mode.get("model_line", "") if isinstance(mode, dict) else ""
    # кто отвечает — без названия модели (запись 02.12 07:30, блок 1): «Отвечает ИИ…» или «Отвечают правила…»
    named = line.startswith(("Отвечает ", "Отвечают "))
    s.ok(status == 200 and named, "помощник банка из ТЗ: строка о модели", f"{status} {line}")
    print(f"       {line}", flush=True)
    status, reply, _ = s.call("POST", "/agent/api/v1/chat", {"message": "Сколько у меня денег?"}, token=token, head=tz)
    said = reply.get("summary", "") if isinstance(reply, dict) else ""
    money = "BYN" in said or "нет счетов" in said.lower()
    good = status == 200 and reply.get("kind") in ("answer", "error") and money
    s.ok(good, "помощник банка из ТЗ: отвечает про деньги по данным банка", f"{status} {said[:80]}")
    rid = {"X-Request-ID": "6f1c1c1e-0b6a-4b7e-9d43-2c1a3a1a9a12"}
    status, rows, _ = s.call("GET", "/bank-tz/api/internal/v1/actions", token=token, head=rid)
    by_assistant = status == 200 and isinstance(rows, list) and any(r.get("actor") == "assistant" for r in rows)
    s.ok(by_assistant, "банк из ТЗ: запросы помощника видны в журнале действий", str(status))
    status, _, _ = s.call("POST", f"/bank-tz/api/api/v1/clients/{body[0]['id']}/documents/1/sign",
                          {"signerId": 1, "signType": "OTP_SMS", "signature": "000000"}, token=token,
                          head={**rid, "X-Idempotency-Key": "6f1c1c1e-0b6a-4b7e-9d43-2c1a3a1a9a13"})  # fmt: skip
    s.ok(status == 403, "банк из ТЗ: пропуск помощника не подписывает", f"ответ {status}")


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
        if status == 200:
            in_talk(s, lambda: check_talk(s, str(token), "клиент"))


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
    in_talk(s, lambda: check_after_sign(s, access, doc))
    in_talk(s, lambda: check_talk(s, access, "гость"))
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


def check(base: str, strict: bool = False, gap: float = GAP_S) -> int:
    s = Site(base)
    s.gap = gap
    print(f"Проверка сайта {s.base}")
    check_pages(s)
    check_closed(s)
    check_tz(s)
    check_guest(s)
    check_staff(s)
    check_switch(s)
    print(f"Проверок {s.done}, не прошло {s.failed}; разговор и кнопки: {s.talk_done}, не прошло {s.talk_failed}")
    print("TALK=OK" if not s.talk_failed else "TALK=FAIL")
    print("SITE=OK" if not s.failed else "SITE=FAIL")
    return 0 if not s.failed and not (strict and s.talk_failed) else 1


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


def run_local(root: Path = ROOT, strict: bool = False) -> int:
    """Тот же сайт одним процессом здесь: без настоящей модели и бота; пароли и ключ данных — случайные на запуск."""
    import base64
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
                "HW_PUBLIC_RATE_PER_MIN": "1000", "HW_GUEST_GAP_S": "0.2", "HW_GUEST_MESSAGES": "300",
                # сервер сайта без ключа шифрования не стартует: здесь — разовый ключ на этот запуск, не сохраняется
                "HW_DATA_KEY": base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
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
                code = check(address, strict, gap=0.3)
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
    parser.add_argument("--strict", action="store_true", help="разговор и кнопки тоже решают, прошла ли проверка")
    args = parser.parse_args(argv)
    if args.local:
        return run_local(strict=args.strict)
    address = args.address or json.loads((ROOT / "deploy" / "site.json").read_text(encoding="utf-8"))["address"]
    return check(address, args.strict)


if __name__ == "__main__":
    sys.exit(main())

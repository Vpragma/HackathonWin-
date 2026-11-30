"""scripts/release_check.py: полный проход на поддельных банке и помощнике, через scripts/serve.py.

Здесь проверяется сам скрипт — запуск, один адрес, вход, чат, поток SSE, сквозной путь подписи до «исполнен»,
итоговая строка и то, что после проверки не остаётся процессов. Настоящие сервисы проверяет запуск скрипта.
"""

from __future__ import annotations

import random
import socket
import sys

import pytest

from scripts import release_check

dev = release_check.dev
hwcommon = release_check.hw

FAKE_BANK = """from fastapi import FastAPI, Header, HTTPException

app = FastAPI()


def need(authorization, token):
    if authorization != "Bearer " + token:
        raise HTTPException(status_code=401)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/auth/demo-login")
def login(body: dict):
    assert body == {"profile": "main"}
    return {"access_token": "a1", "sign_token": "s1", "phone_token": "p1"}


@app.get("/v1/accounts")
def accounts(authorization: str = Header(default="")):
    need(authorization, "a1")
    return {"items": [{"id": "acc_1"}], "next_cursor": None}


GUESTS = []


@app.post("/v1/auth/guest-login")
def guest_login():
    GUESTS.append(f"g{len(GUESTS) + 1}")
    token = GUESTS[-1]
    return {"access_token": token, "sign_token": "s" + token, "phone_token": "p" + token}


@app.get("/v1/documents/{doc_id}")
def document(doc_id: str, authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ")
    if token in GUESTS:
        if doc_id != "doc_" + token:
            raise HTTPException(status_code=404)  # чужой документ банк не показывает
    else:
        need(authorization, "a1")
    return {"id": doc_id, "number": "139", "amount": "800.00", "status": "DRAFT", "fingerprint": "fp1"}


@app.get("/v1/phone/messages")
def phone(authorization: str = Header(default="")):
    need(authorization, "p1")
    return {"items": [{"id": "m1", "document_id": "doc_1", "code": "123456", "text": "Код 123456"}]}
"""

FAKE_AGENT = """from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse

app = FastAPI()
KIND = "KIND_PLACEHOLDER"


def need(authorization, token):
    if authorization != "Bearer " + token:
        raise HTTPException(status_code=401)


@app.get("/health")
def health():
    return {"status": "ok"}


CALLS = {}


@app.post("/v1/chat")
def chat(body: dict, authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ")
    if token.startswith("g"):  # гость песочницы «попробуйте сами»
        CALLS[token] = CALLS.get(token, 0) + 1
        if "Заплати" in body["message"]:
            pending = {"document_id": "doc_" + token, "document_number": "1", "fingerprint": "fp1"}
            return {"kind": "confirmation_required", "summary": "Готово", "trace_id": "tr_" + token,
                    "session_id": "s_" + token, "pending_action": pending}
        reason = "guest_budget" if CALLS[token] > 1 else "no_model"
        return {"kind": "answer", "summary": "Остатки", "trace_id": "tr", "session_id": "s", "summary_reason": reason}
    need(authorization, "a1")
    if KIND == "answer" and "Заплати" in body["message"]:
        pending = {"document_id": "doc_1", "document_number": "139", "fingerprint": "fp1"}
        return {"kind": "confirmation_required", "summary": "Готово, осталось подписать", "trace_id": "tr_2",
                "session_id": "s_1", "pending_action": pending}
    return {"kind": KIND, "summary": "На счёте 12 400,00 BYN", "trace_id": "tr_1", "session_id": "s_1"}


@app.post("/v1/chat/stream")
async def stream(body: dict, authorization: str = Header(default="")):
    async def events():
        yield "event: state\\ndata: {}\\n\\n"
        yield "event: answer\\ndata: {}\\n\\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/v1/confirm/{doc_id}/code")
def code(doc_id: str, body: dict, authorization: str = Header(default="")):
    need(authorization, "s1")
    return {"challenge_id": "ch_1", "document_id": doc_id, "fingerprint": body["fingerprint"]}


@app.post("/v1/confirm/{doc_id}/sign")
def sign(doc_id: str, body: dict, authorization: str = Header(default="")):
    need(authorization, "s1")
    assert body == {"fingerprint": "fp1", "challenge_id": "ch_1", "code": "123456"}
    return {"id": doc_id, "status": "SIGNED"}


@app.get("/v1/confirm/{doc_id}/status")
def status(doc_id: str, authorization: str = Header(default="")):
    need(authorization, "s1")
    return {"id": doc_id, "status": "EXECUTED"}


@app.get("/v1/traces/{trace_id}")
def trace(trace_id: str, level: int | None = None, authorization: str = Header(default="")):
    need(authorization, "a1")
    if level:
        line = "«Заплати [КОНТРАГЕНТ_1] 800» — шагов: 2"
        return {"trace_id": trace_id, "level": level, "kind": "short", "line": line}
    return [{"event": "user_message"}, {"event": "llm_call", "model": "stub-rules"}]


@app.get("/v1/documents/{doc_id}/passport")
def passport(doc_id: str, authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ")
    if token.startswith("g") and doc_id != "doc_" + token:
        raise HTTPException(status_code=404)
    if not token.startswith("g"):
        need(authorization, "a1")
    return {"document_id": doc_id, "status": "EXECUTED", "confirmation": {"method": "code"},
            "user_message": "Заплати [КОНТРАГЕНТ_1] 800 за аренду"}
"""


def free_base() -> int:
    """Шесть свободных портов подряд вне динамического диапазона Windows (49152+), где их разбирают клиенты."""
    rng = random.Random()
    for _ in range(200):
        base = rng.randrange(20000, 40000, 10)
        if not any(hwcommon.port_busy(base + i) for i in range(6)):
            return base
    raise RuntimeError("нет шести свободных портов подряд")


@pytest.fixture
def fake_project(tmp_path, monkeypatch):
    def make(kind: str = "answer") -> int:
        bank, agent, dist = tmp_path / "банк", tmp_path / "помощник", tmp_path / "dist"
        for d in (bank, agent, dist):
            d.mkdir()
        (bank / "main.py").write_text(FAKE_BANK, encoding="utf-8")
        (agent / "main.py").write_text(FAKE_AGENT.replace("KIND_PLACEHOLDER", kind), encoding="utf-8")
        (dist / "index.html").write_text("<!doctype html><html><div id=root></div></html>", encoding="utf-8")
        services = (
            hwcommon.Service("mockbank", str(bank), 0, "Банк А", "HW_BANK_URL"),
            hwcommon.Service("agent", str(agent), 1, "Помощник", "HW_AGENT_URL"),
        )
        monkeypatch.setattr(hwcommon, "SERVICES", services)
        # сервисы — на том же Python, на котором идут тесты: в рабочей копии помощника своего .venv нет
        monkeypatch.setattr(hwcommon, "tools_python", lambda: (sys.executable, True))
        monkeypatch.setattr(hwcommon.Profile, "logs_dir", property(lambda self: tmp_path / "logs"))
        monkeypatch.setattr(hwcommon.Profile, "data_dir", property(lambda self: tmp_path / "data"))
        monkeypatch.setattr(release_check.reset_demo, "SCAN_EXTRA_APPS", False)  # настоящие apps/* не трогаем
        monkeypatch.setattr(release_check, "STATUS_WAIT_S", 5)
        monkeypatch.setenv("HW_WEB_DIST", str(dist))
        monkeypatch.setattr(dev, "ensure_build", lambda env, force=False: (True, "тестовая сборка"))
        monkeypatch.setattr(release_check.check, "find_secrets", lambda base: (1, []))

        def web_unit(profile, python, mode):
            port = profile.web_port
            args = [python, str(hwcommon.ROOT / "scripts" / "serve.py"), "--port", str(port)]
            return dev.Unit("web", "Интерфейс", port, f"http://127.0.0.1:{port}", profile.web_url, args,
                            health_path="/_serve/health")  # fmt: skip

        monkeypatch.setattr(dev, "web_unit", web_unit)
        return free_base()

    return make


def test_full_pass_through_single_address(fake_project, capsys):
    base = fake_project("answer")
    assert release_check.main(["--port-base", str(base)]) == 0
    out = capsys.readouterr().out
    for line in (
        "[ OK ] пересылка /bank/api/health",
        "[ OK ] пересылка /agent/api/health",
        "[ OK ] снаружи закрыто: /bank/api/_service/reset — ответ 404",
        "[ OK ] вход «демо-ИП» через /bank/api — получены три пропуска",
        "[ OK ] счета через /bank/api — счетов: 1",
        "[ OK ] чат: «Сколько у меня денег?» — kind=answer",
        "[ OK ] чат потоком SSE — state → answer; кусков по сети:",
        "[ OK ] чат: «Заплати Ковалёву 800 за аренду» — kind=confirmation_required",
        "[ OK ] сквозной путь: черновик — документ № 139",
        "[ OK ] сквозной путь: карточка из банка — сумма 800.00, статус DRAFT, отпечаток совпал",
        "[ OK ] сквозной путь: запрос кода (sign_token)",
        "[ OK ] сквозной путь: код из «телефона» (phone_token)",
        "[ OK ] сквозной путь: подпись — статус SIGNED",
        "[ OK ] сквозной путь: статус «исполнен» — SIGNED → EXECUTED",
        "[ OK ] паспорт платежа через /agent/api — статус EXECUTED, подтверждение: code, имён нет: да",
        "[ OK ] «Почему так?» — коротко — «Заплати [КОНТРАГЕНТ_1] 800» — шагов: 2",
        "[ OK ] в журнале модель — заглушка (Р-42) — model: stub-rules",
        "[ OK ] всё остановлено",
    ):
        assert line in out, line
    assert out.strip().splitlines()[-1] == "RELEASE=OK"
    assert not any(hwcommon.port_busy(base + i) for i in (0, 1, 5))


def test_agent_error_fails_release(fake_project, capsys):
    base = fake_project("error")
    assert release_check.main(["--port-base", str(base)]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] чат: «Сколько у меня денег?» — kind=error" in out
    assert "[FAIL] сквозной путь: черновик" in out
    assert "[ OK ] всё остановлено" in out
    assert out.strip().splitlines()[-1] == "RELEASE=FAIL"


def test_busy_port_fails_without_starting(fake_project, capsys):
    base = fake_project("answer")
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", base + 1))
        holder.listen(1)
        assert release_check.main(["--port-base", str(base)]) == 1
    out = capsys.readouterr().out
    assert "заняты" in out and str(base + 1) in out
    assert out.strip().splitlines()[-1] == "RELEASE=FAIL"


def test_public_mode_guests_and_limits(fake_project, capsys):
    """--public: служебное закрыто, лимиты до модели, два гостя изолированы, потолок гостя — заглушка."""
    base = fake_project("answer")
    assert release_check.main(["--port-base", str(base), "--public"]) == 0
    out = capsys.readouterr().out
    for line in (
        "[ OK ] режим «попробуйте сами» включён",
        "[ OK ] снаружи закрыто: /bank/api/v1/auth/demo-login — ответ 404",
        "[ OK ] снаружи закрыто: /admin/ — ответ 404",
        "[ OK ] длинное сообщение отклонено до модели — ответ 413",
        "[ OK ] частота сообщений ограничена до модели",
        "[ OK ] вход «Попробовать как гость» — два гостя — две песочницы",
        "[ OK ] гости не видят данные друг друга — гость А видит свой черновик: 200; гость Б: [404, 404]",
        "[ OK ] потолок гостя переводит на заглушку — summary_reason=guest_budget",
        "[ OK ] всё остановлено",
    ):
        assert line in out, line
    assert out.strip().splitlines()[-1] == "RELEASE=OK"

"""scripts/release_check.py: полный проход на поддельных банке и помощнике, через scripts/serve.py.

Настоящих сервисов ещё может не быть: здесь проверяется сам скрипт — запуск, один адрес, вход, чат, поток SSE,
итоговая строка и то, что после проверки не остаётся процессов.
"""

from __future__ import annotations

import random

import pytest

from scripts import release_check

dev = release_check.dev
hwcommon = release_check.hw

FAKE_BANK = """from fastapi import FastAPI, Header, HTTPException

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/auth/demo-login")
def login(body: dict):
    assert body == {"profile": "main"}
    return {"access_token": "a1", "sign_token": "s1", "phone_token": "p1"}


@app.get("/v1/accounts")
def accounts(authorization: str = Header(default="")):
    if authorization != "Bearer a1":
        raise HTTPException(status_code=401)
    return {"items": [{"id": "acc_1"}], "next_cursor": None}
"""

FAKE_AGENT = """from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse

app = FastAPI()
KIND = "KIND_PLACEHOLDER"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/chat")
def chat(body: dict, authorization: str = Header(default="")):
    if authorization != "Bearer a1":
        raise HTTPException(status_code=401)
    return {"kind": KIND, "summary": "На счёте 12 400,00 BYN", "trace_id": "tr_1"}


@app.post("/v1/chat/stream")
async def stream(body: dict, authorization: str = Header(default="")):
    async def events():
        yield "event: state\\ndata: {}\\n\\n"
        yield "event: answer\\ndata: {}\\n\\n"

    return StreamingResponse(events(), media_type="text/event-stream")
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
        monkeypatch.setattr(hwcommon.Profile, "logs_dir", property(lambda self: tmp_path / "logs"))
        monkeypatch.setattr(hwcommon.Profile, "data_dir", property(lambda self: tmp_path / "data"))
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
    assert "[ OK ] пересылка /bank/api/health" in out
    assert "[ OK ] пересылка /agent/api/health" in out
    assert "[ OK ] вход «демо-ИП» через /bank/api" in out
    assert "[ OK ] счета через /bank/api — счетов: 1" in out
    assert "[ OK ] чат: «Сколько у меня денег?» — kind=answer" in out
    assert "[ OK ] чат потоком SSE — state → answer" in out
    assert "[ OK ] всё остановлено" in out
    assert out.strip().splitlines()[-1] == "RELEASE=OK"
    assert not any(hwcommon.port_busy(base + i) for i in (0, 1, 5))


def test_agent_error_fails_release(fake_project, capsys):
    base = fake_project("error")
    assert release_check.main(["--port-base", str(base)]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] чат: «Сколько у меня денег?» — kind=error" in out
    assert "[ OK ] всё остановлено" in out
    assert out.strip().splitlines()[-1] == "RELEASE=FAIL"


def test_busy_port_fails_without_starting(fake_project, capsys):
    import socket

    base = fake_project("answer")
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", base + 1))
        holder.listen(1)
        assert release_check.main(["--port-base", str(base)]) == 1
    out = capsys.readouterr().out
    assert "заняты" in out and str(base + 1) in out
    assert out.strip().splitlines()[-1] == "RELEASE=FAIL"

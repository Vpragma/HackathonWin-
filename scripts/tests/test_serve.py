"""scripts/serve.py: один адрес — сборка интерфейса и пересылка к сервисам без буферизации."""

from __future__ import annotations

import json
import socket
import subprocess
import time

import httpx
import pytest
from starlette.testclient import TestClient

from scripts import serve
from scripts.tests.test_dev import free_port, hwcommon

SSE_APP = """import asyncio

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/chat/stream")
async def stream():
    async def events():
        yield "event: state\\ndata: {}\\n\\n"
        await asyncio.sleep(1.5)
        yield "event: answer\\ndata: {}\\n\\n"

    return StreamingResponse(events(), media_type="text/event-stream")
"""


@pytest.fixture
def dist(tmp_path):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    (web / "assets" / "app-1a2b.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("не отдавать", encoding="utf-8")
    return web


def streamed(status: int, payload: object, headers: dict[str, str] | None = None) -> httpx.Response:
    """Ответ с телом-потоком, как у настоящего сервиса (тело с json= httpx читает заранее)."""
    body = json.dumps(payload).encode("utf-8")

    async def chunks():
        yield body

    return httpx.Response(status, content=chunks(), headers={"content-type": "application/json", **(headers or {})})


def make_client(dist, handler):
    targets = {
        "/bank/api": ("http://bank.test", "Банк А"),
        "/agent/api": ("http://agent.test", "Помощник"),
        "/bank-b/api": ("http://bankb.test", "Банк Б"),
        "/registry/api": ("http://registry.test", "Реестры"),
    }
    app = serve.create_app(web_dist=dist, admin_dist=dist / "nope", targets=targets,
                           transport=httpx.MockTransport(handler))  # fmt: skip
    return TestClient(app)


def test_prefix_is_stripped_and_request_forwarded(dist):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content
        return streamed(201, {"ok": True}, {"X-Trace-Id": "tr_1"})

    with make_client(dist, handler) as client:
        resp = client.post("/agent/api/v1/chat?x=1", json={"message": "Сколько у меня денег?"},
                           headers={"Authorization": "Bearer t"})  # fmt: skip
    assert resp.status_code == 201 and resp.json() == {"ok": True}
    assert resp.headers["x-trace-id"] == "tr_1"
    assert seen["url"] == "http://agent.test/v1/chat?x=1"
    assert seen["auth"] == "Bearer t"
    assert "Сколько у меня денег?" in seen["body"].decode("utf-8")


def test_every_prefix_goes_to_its_service(dist):
    hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append((request.url.host, request.url.path))
        return streamed(200, {})

    with make_client(dist, handler) as client:
        for path in ("/bank/api/health", "/agent/api/health", "/bank-b/api/health", "/registry/api/health"):
            assert client.get(path).status_code == 200
    assert hosts == [("bank.test", "/health"), ("agent.test", "/health"), ("bankb.test", "/health"),
                     ("registry.test", "/health")]  # fmt: skip


def test_service_down_gives_clear_error(dist):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("отказ", request=request)

    with make_client(dist, handler) as client:
        resp = client.get("/bank/api/v1/accounts")
    assert resp.status_code == 502
    err = resp.json()["error"]
    assert err["code"] == "SERVICE_UNAVAILABLE" and "Банк А" in err["message"]


@pytest.mark.parametrize(
    ("method", "error", "calls", "status"),
    [
        ("POST", httpx.ConnectError, 2, 200),  # до сервиса ничего не дошло — повторить можно
        ("POST", httpx.ConnectTimeout, 2, 200),
        ("POST", httpx.PoolTimeout, 2, 200),
        ("POST", httpx.RemoteProtocolError, 1, 502),  # мог дойти: второй раз — второй документ
        ("POST", httpx.ReadError, 1, 502),
        ("GET", httpx.RemoteProtocolError, 2, 200),  # чтение повторяется при любом обрыве
        ("GET", httpx.ReadError, 2, 200),
    ],
)
def test_proxy_repeats_only_what_cannot_double(dist, method, error, calls, status):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content.decode())
        if len(seen) == 1:
            raise error("обрыв")
        return httpx.Response(200, json={"ok": True})

    with make_client(dist, handler) as client:
        resp = client.request(method, "/agent/api/v1/chat/stream", content="тело" if method == "POST" else None)
    assert resp.status_code == status
    assert len(seen) == calls
    assert len(set(seen)) == 1  # второй раз ушло то же самое


def test_static_files_and_spa_fallback(dist):
    with make_client(dist, lambda r: httpx.Response(500)) as client:
        index = client.get("/")
        assert index.status_code == 200 and "root" in index.text
        assert client.get("/documents/doc_1").text == index.text  # маршрут интерфейса
        asset = client.get("/assets/app-1a2b.js")
        assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
        assert client.get("/assets/missing.js").status_code == 404
        for sneaky in ("/../secret.txt", "/..%2Fsecret.txt", "/assets/..%2F..%2Fsecret.txt"):
            assert "не отдавать" not in client.get(sneaky).text
        assert client.get("/_serve/health").json()["web_built"] is True


@pytest.mark.security
def test_security_headers_everywhere(dist):
    """Р-27: страница и ответы сервисов идут с CSP без встроенных скриптов и eval."""

    def handler(request: httpx.Request) -> httpx.Response:
        return streamed(200, {}, {"Content-Security-Policy": "script-src *"})  # сервис не ослабит политику

    with make_client(dist, handler) as client:
        for path in ("/", "/assets/app-1a2b.js", "/agent/api/health", "/_serve/health"):
            resp = client.get(path)
            csp = resp.headers["content-security-policy"]
            assert "script-src 'self'" in csp, path
            assert "unsafe-inline" not in csp.split("script-src", 1)[1].split(";", 1)[0], path
            assert "unsafe-eval" not in csp, path
            assert "script-src *" not in csp, path
            assert resp.headers["x-content-type-options"] == "nosniff"
            assert resp.headers["x-frame-options"] == "DENY"
            assert len(resp.headers.get_list("content-security-policy")) == 1


SERVICE_SPELLINGS = (
    "/bank/api/_service/reset",
    "/bank/api//_service/reset",
    "/bank/api/v1/../_service/reset",
    "/bank/api/%5Fservice/reset",
    "/bank/api/%255Fservice/reset",
    "/bank/api/%2F_service/reset",
    "/bank/api/./_service/reset",
    "/bank/api/_SERVICE/reset",
    "/bank/api/v1\\..\\_service/reset",
    "/agent/api/_service/state",
    "/registry/api/_service/faults",
    "/bank-b/api/_service/clock",
    "/bank-tz/api/_service/reset",
    "/bank-tz/api/_service/faults/documents",
)


def recording_client(dist, seen, **kwargs):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("x-service-key")))
        return httpx.Response(200, json={"reached": True})  # тело прочитано заранее — так тоже работает

    targets = {p: (f"http://{p.strip('/').replace('/', '-')}.test", p) for p in serve.upstreams({})}
    app = serve.create_app(web_dist=dist, admin_dist=dist / "nope", targets=targets,
                           transport=httpx.MockTransport(handler), **kwargs)  # fmt: skip
    return TestClient(app)


@pytest.mark.security
@pytest.mark.parametrize("path", SERVICE_SPELLINGS)
def test_service_paths_closed_without_console(dist, path):
    """Р-37, tc80f: снаружи служебные точки недоступны ни в каком написании, к сервису запрос не идёт."""
    seen: list = []
    with recording_client(dist, seen, console=False, service_key="k-run") as client:
        for method in ("GET", "POST", "DELETE"):
            resp = client.request(method, path, headers={"X-Service-Key": "guessed-key"})
            assert resp.status_code == 404, f"{method} {path}"
    assert seen == []


@pytest.mark.security
def test_console_lets_only_banks_through_with_proxy_key(dist):
    seen: list = []
    with recording_client(dist, seen, console=True, service_key="k-run") as client:
        assert (
            client.post("/bank/api/v1/../_service/reset", headers={"X-Service-Key": "foreign-key"}).status_code == 200
        )
        assert client.post("/bank-b/api/_service/reset").status_code == 200
        assert client.post("/agent/api/_service/reset").status_code == 404
        assert client.post("/registry/api/_service/faults").status_code == 404
    assert seen == [("/_service/reset", "k-run"), ("/_service/reset", "k-run")]


@pytest.mark.security
def test_console_opens_only_assistant_switch_on_agent(dist):
    """BACKLOG 2.18: у помощника пульту открыт только выключатель; ключ подставляет прокси, а не браузер."""
    seen: list = []
    with recording_client(dist, seen, console=True, service_key="k-run") as client:
        ok = client.post("/agent/api/_service/assistant", json={"enabled": False}, headers={"X-Service-Key": "x"})
        assert ok.status_code == 200
        assert client.get("/agent/api/v1/../_service/assistant").status_code == 200
        for closed in ("/agent/api/_service/assistant/x", "/agent/api/_service", "/agent/api/_service/state",
                       "/registry/api/_service/assistant"):  # fmt: skip
            assert client.post(closed).status_code == 404, closed
    assert seen == [("/_service/assistant", "k-run"), ("/_service/assistant", "k-run")]
    seen.clear()
    with recording_client(dist, seen, console=False, service_key="k-run") as client:
        assert client.post("/agent/api/_service/assistant", json={"enabled": False}).status_code == 404
    with recording_client(dist, seen, console=True, service_key="k-run", public=True) as client:
        assert client.post("/agent/api/_service/assistant", json={"enabled": False}).status_code == 404
    assert seen == []


@pytest.mark.security
def test_console_without_key_stays_closed(dist):
    seen: list = []
    with recording_client(dist, seen, console=True, service_key=None) as client:
        assert client.post("/bank/api/_service/reset").status_code == 404
    assert seen == []


@pytest.mark.security
def test_browser_cannot_send_service_key(dist):
    seen: list = []
    with recording_client(dist, seen, console=False, service_key="k-run") as client:
        assert client.get("/bank/api/v1/accounts", headers={"X-Service-Key": "guessed-key"}).json() == {"reached": True}
    assert seen == [("/v1/accounts", None)]


def test_normalize_tail():
    assert serve.normalize_tail("/v1/accounts") == "/v1/accounts"
    assert serve.normalize_tail("") == "/"
    assert serve.normalize_tail("//v1/./x/../accounts/") == "/v1/accounts/"
    assert serve.normalize_tail("/%2E%2E/%5Fservice") == "/_service"


def test_not_built_is_explained(tmp_path):
    with make_client(tmp_path / "empty", lambda r: httpx.Response(500)) as client:
        resp = client.get("/")
    assert resp.status_code == 503 and "npm run build" in resp.json()["error"]["message"]


def test_safe_file_blocks_traversal(dist):
    assert serve.safe_file(dist, "index.html") is not None
    assert serve.safe_file(dist, "../secret.txt") is None


def test_upstreams_from_port_base():
    table = serve.upstreams({"HW_PORT_BASE": "8260"})
    assert table["/bank/api"][0] == "http://127.0.0.1:8260"
    assert table["/agent/api"][0] == "http://127.0.0.1:8261"
    assert table["/registry/api"][0] == "http://127.0.0.1:8263"
    assert serve.upstreams({"HW_AGENT_URL": "http://x:1/"})["/agent/api"][0] == "http://x:1"


def _wait(port: int, proc: subprocess.Popen, path: str) -> None:
    deadline = time.monotonic() + 30
    while True:
        assert proc.poll() is None, "процесс упал при запуске"
        try:
            if httpx.get(f"http://127.0.0.1:{port}{path}", timeout=1).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        assert time.monotonic() < deadline, "не поднялся за 30 секунд"
        time.sleep(0.3)


def test_sse_is_not_buffered(tmp_path, dist):
    """Первое событие доходит через serve.py сразу, а не вместе с последним через полторы секунды."""
    (tmp_path / "up").mkdir()
    (tmp_path / "up" / "main.py").write_text(SSE_APP, encoding="utf-8")
    python, _ = hwcommon.tools_python()
    up_port, front_port = free_port(), free_port()
    env = hwcommon.base_env({"HW_AGENT_URL": f"http://127.0.0.1:{up_port}"})
    procs = []
    try:
        procs.append(subprocess.Popen(
            [python, "-m", "uvicorn", "--app-dir", str(tmp_path / "up"), "main:app", "--port", str(up_port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **hwcommon.group_kwargs(),
        ))  # fmt: skip
        procs.append(subprocess.Popen(
            [python, str(hwcommon.ROOT / "scripts" / "serve.py"), "--port", str(front_port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **hwcommon.group_kwargs(),
        ))  # fmt: skip
        _wait(up_port, procs[0], "/health")
        _wait(front_port, procs[1], "/_serve/health")
        start = time.monotonic()
        arrivals = []
        url = f"http://127.0.0.1:{front_port}/agent/api/v1/chat/stream"
        with httpx.stream("POST", url, json={}, timeout=10) as resp:
            assert resp.headers["content-type"].startswith("text/event-stream")
            for line in resp.iter_lines():
                if line.startswith("event:"):
                    arrivals.append((line, time.monotonic() - start))
        assert [a[0] for a in arrivals] == ["event: state", "event: answer"]
        # Буферизация склеила бы события: оба пришли бы вместе. Между ними должна остаться пауза сервиса.
        gap = arrivals[1][1] - arrivals[0][1]
        assert gap >= 1.0, f"события пришли вместе — ответ буферизуется: {arrivals}"
    finally:
        for proc in procs:
            hwcommon.kill_tree(proc)
    with socket.socket() as s:
        s.bind(("127.0.0.1", front_port))  # порт освобождён: процессов не осталось


# --- Режим «попробуйте сами» (4.8) -----------------------------------------------------------------
class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def public_client(dist, seen, *, limits=None, clock=None, console=False):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"ok": True})

    targets = {p: (f"http://{p.strip('/').replace('/', '-')}.test", p) for p in serve.upstreams({})}
    app = serve.create_app(
        web_dist=dist, admin_dist=dist, targets=targets, transport=httpx.MockTransport(handler), public=True,
        console=console, service_key="k-run", limits=limits or serve.PublicLimits(), clock=clock or FakeClock(),
    )  # fmt: skip
    return TestClient(app)


@pytest.mark.security
def test_public_closes_service_admin_and_shared_demo_login(dist):
    seen: list = []
    with public_client(dist, seen, console=True) as client:  # даже если пульт включили по ошибке
        assert client.get("/_serve/config").json() == {"public": True}
        for method, path in (
            ("POST", "/bank/api/v1/auth/demo-login"),
            ("POST", "/bank/api/_service/reset"),
            ("POST", "/bank/api/v1/../_service/faults"),
            ("POST", "/agent/api/v1/admin/assistant/disable"),
            ("GET", "/bank/api/v1/Admin/stats"),
            ("GET", "/admin/"),
        ):
            assert client.request(method, path, json={}).status_code == 404, path
        assert client.post("/bank/api/v1/auth/guest-login", json={}).status_code == 200
    assert seen == ["/v1/auth/guest-login"]  # закрытое до сервисов не дошло


@pytest.mark.security
def test_public_limits_message_length_and_rate(dist):
    clock = FakeClock()
    limits = serve.PublicLimits(rate_per_min=2, chat_per_day=3, max_message=10)
    seen: list = []
    with public_client(dist, seen, limits=limits, clock=clock) as client:
        auth = {"Authorization": "Bearer guest-a"}
        too_long = client.post("/agent/api/v1/chat", json={"message": "x" * 11}, headers=auth)
        assert too_long.status_code == 413 and too_long.json()["error"]["code"] == "MESSAGE_TOO_LONG"
        assert client.post("/agent/api/v1/chat", json={"message": "привет"}, headers=auth).status_code == 200
        assert client.post("/agent/api/v1/chat/stream", json={"message": "ещё"}, headers=auth).status_code == 200
        burst = client.post("/agent/api/v1/chat", json={"message": "и ещё"}, headers=auth)
        assert burst.status_code == 429 and burst.json()["error"]["code"] == "RATE_LIMIT"
        assert burst.headers["retry-after"] == "60"
        other = client.post("/agent/api/v1/chat", json={"message": "я другой"}, headers={"Authorization": "Bearer b"})
        assert other.status_code == 200  # у другого гостя свой счёт
        clock.now += 61
        assert client.post("/agent/api/v1/chat", json={"message": "снова"}, headers=auth).status_code == 200
        clock.now += 61
        day = client.post("/agent/api/v1/chat", json={"message": "четвёртый"}, headers=auth)
        assert day.status_code == 429 and day.json()["error"]["code"] == "DAILY_LIMIT"
    assert seen.count("/v1/chat") + seen.count("/v1/chat/stream") == 4


@pytest.mark.security
def test_public_limits_new_sandboxes_per_address(dist):
    seen: list = []
    with public_client(dist, seen, limits=serve.PublicLimits(guest_logins_per_hour=2)) as client:
        codes = [client.post("/bank/api/v1/auth/guest-login", json={}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_not_public_has_no_limits(dist):
    seen: list = []
    targets = {p: (f"http://{p.strip('/').replace('/', '-')}.test", p) for p in serve.upstreams({})}
    transport = httpx.MockTransport(lambda r: seen.append(r.url.path) or httpx.Response(200))
    limits = serve.PublicLimits(rate_per_min=1)
    app = serve.create_app(web_dist=dist, targets=targets, public=False, limits=limits, transport=transport)
    with TestClient(app) as client:
        assert client.get("/_serve/config").json() == {"public": False}
        for _ in range(5):
            assert client.post("/agent/api/v1/chat", json={"message": "x" * 5000}).status_code == 200
        assert client.post("/bank/api/v1/auth/demo-login", json={}).status_code == 200


def test_public_mode_from_env():
    assert serve.is_public_mode({"HW_PROFILE": "public"}) and serve.is_public_mode({"HW_PUBLIC": "1"})
    assert not serve.is_public_mode({"HW_PROFILE": "demo"})
    lim = serve.PublicLimits.from_env({"HW_PUBLIC_RATE_PER_MIN": "3", "HW_TRUST_FORWARDED": "1"})
    assert lim.rate_per_min == 3 and lim.trust_forwarded and lim.chat_per_day == serve.PublicLimits.chat_per_day


def test_writes_never_reuse_an_idle_connection(dist):
    """Запись повторить нельзя, поэтому она не должна уйти в соединение, которое сервис уже закрыл: у записи свой
    клиент без простаивающих соединений. Полный прогон 01.12: один из 171 сценариев получил 502 «ReadError» на POST
    помощнику."""
    used: list[tuple[str, str]] = []
    with make_client(dist, lambda request: httpx.Response(200, json={"ok": True})) as client:
        state = client.app.state
        for name in ("client", "client_write"):
            inner = getattr(state, name)

            async def spy(request, *args, _name=name, _send=inner.send, **kwargs):
                used.append((_name, request.method))
                return await _send(request, *args, **kwargs)

            inner.send = spy
        assert client.get("/bank/api/v1/accounts").status_code == 200
        assert client.post("/agent/api/v1/chat/stream", content="тело").status_code == 200
        assert client.patch("/bank/api/v1/documents/1", content="{}").status_code == 200
    assert used == [("client", "GET"), ("client_write", "POST"), ("client_write", "PATCH")]
    # настоящий транспорт: у клиента записи простаивающих соединений нет вовсе
    targets = {"/bank/api": ("http://127.0.0.1:9", "Банк А")}
    with TestClient(serve.create_app(web_dist=dist, admin_dist=dist / "nope", targets=targets)) as real:
        pool = real.app.state.client_write._transport._pool
        assert pool._max_keepalive_connections == 0
        assert real.app.state.client._transport._pool._max_keepalive_connections == 20

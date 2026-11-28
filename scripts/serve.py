"""Сборка для показа: один адрес отдаёт собранный интерфейс и пересылает запросы к сервисам.

    .venv/Scripts/python.exe scripts/serve.py --port 5173          # обычно его запускает dev.py
    .venv/Scripts/python.exe scripts/serve.py --port 8080 --host 0.0.0.0   # на сервере, за обратным прокси

Что где (apps/common/CONTRACTS.md, раздел 3; решения Р-02 и Р-03):
- /bank/api/…      → банк А     (HW_BANK_URL,     по умолчанию база + 0)
- /agent/api/…     → помощник   (HW_AGENT_URL,    база + 1)
- /bank-b/api/…    → банк Б     (HW_BANK_B_URL,   база + 2)
- /registry/api/…  → реестры    (HW_REGISTRY_URL, база + 3)
- /admin/…         → apps/admin/dist, если админ-панель собрана отдельно
- всё остальное    → apps/web/dist; неизвестный путь без расширения — index.html (маршруты интерфейса)

Префикс срезается: /bank/api/v1/accounts → банк /v1/accounts. Ответы идут потоком, без буферизации,
поэтому SSE помощника (POST /agent/api/v1/chat/stream) доходит до браузера по событию.
Собственная проверка живости — GET /_serve/health.

Служебные точки сервисов (/_service/*) снаружи закрыты: 404 при любом написании пути, к сервису запрос не идёт.
Только при HW_DEMO_CONSOLE=1 (пульт сбоев на локальном показе) прокси пускает /bank/api/_service/* и
/bank-b/api/_service/* и сам подставляет X-Service-Key из HW_BANK_SERVICE_KEY; ключ от браузера отбрасывается.
На всех ответах — Content-Security-Policy со script-src 'self' (Р-27).
"""

from __future__ import annotations

import argparse
import os
import posixpath
import sys
import urllib.parse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

ROOT = Path(__file__).resolve().parent.parent
HUMAN_PORT_BASE = 8100

# Заголовки одного соединения: дальше прокси их не передаёт (RFC 9110, раздел 7.6.1).
HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


# Р-27: чужой HTML не выполняется. Скрипты — только свои файлы: ни встроенных, ни eval. Стили React задаёт
# атрибутом style, поэтому для стилей встроенное разрешено — это не исполнение кода.
CSP = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "media-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"content-security-policy", CSP.encode("ascii")),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"permissions-policy", b"camera=(self), microphone=(self), geolocation=()"),
)


class SecurityHeaders:
    """Заголовки безопасности на каждом ответе. Чистый ASGI: поток SSE не копится и не задерживается."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                names = {name for name, _ in SECURITY_HEADERS}
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                message = {**message, "headers": [*headers, *SECURITY_HEADERS]}
            await send(message)

        await self.app(scope, receive, send_with_headers)


def upstreams(env: dict[str, str] | None = None) -> dict[str, tuple[str, str]]:
    """Префикс → (адрес сервиса, как назвать). Адреса — из окружения, иначе от HW_PORT_BASE."""
    source = os.environ if env is None else env
    base = int(source.get("HW_PORT_BASE") or HUMAN_PORT_BASE)

    def pick(names: tuple[str, ...], offset: int) -> str:
        for name in names:
            value = (source.get(name) or "").strip()
            if value:
                return value.rstrip("/")
        return f"http://127.0.0.1:{base + offset}"

    return {
        "/bank/api": (pick(("HW_BANK_URL", "HW_BANK_A_URL"), 0), "Банк А"),
        "/agent/api": (pick(("HW_AGENT_URL",), 1), "Помощник"),
        "/bank-b/api": (pick(("HW_BANK_B_URL",), 2), "Банк Б"),
        "/registry/api": (pick(("HW_REGISTRY_URL",), 3), "Реестры"),
    }


# Служебные точки банка (/_service/*: сброс, пульт сбоев, фикстуры, часы). Р-37: через публичный адрес — 404;
# только при включённом пульте (HW_DEMO_CONSOLE=1) прокси пускает к банкам и сам подставляет ключ.
SERVICE_SEGMENT = "_service"
SERVICE_KEY_HEADER = "X-Service-Key"
CONSOLE_PREFIXES = ("/bank/api", "/bank-b/api")


def normalize_tail(tail: str) -> str:
    """Путь после префикса в одном написании: %XX раскодированы (и дважды закодированные тоже),
    обратные косые — прямые, //, ./ и ../ схлопнуты. Сервису уходит именно он."""
    text = tail
    for _ in range(5):
        decoded = urllib.parse.unquote(text)
        if decoded == text:
            break
        text = decoded
    text = text.replace("\\", "/")
    norm = posixpath.normpath("/" + text.lstrip("/"))
    if text.endswith("/") and norm != "/":
        norm += "/"
    return norm


def is_service_path(norm: str) -> bool:
    return any(part.strip().lower() == SERVICE_SEGMENT for part in norm.split("/"))


def not_found() -> JSONResponse:
    return JSONResponse({"error": {"code": "NOT_FOUND", "message": "Нет такого адреса"}}, status_code=404)


def default_web_dist() -> Path:
    """Каталог сборки интерфейса: HW_WEB_DIST, если задан (тесты, сервер), иначе apps/web/dist."""
    override = (os.environ.get("HW_WEB_DIST") or "").strip()
    return Path(override) if override else ROOT / "apps" / "web" / "dist"


def safe_file(base: Path, rel_path: str) -> Path | None:
    """Файл внутри base или None. Выход за пределы каталога (../) не пропускаем."""
    if not base.is_dir():
        return None
    candidate = (base / rel_path.lstrip("/")).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def static_response(dist: Path, path: str) -> Response:
    found = safe_file(dist, path) if path not in ("", "/") else None
    if found is not None:
        headers = {}
        if "/assets/" in found.as_posix():
            headers["Cache-Control"] = "public, max-age=31536000, immutable"  # у файлов сборки хэш в имени
        return FileResponse(found, headers=headers)
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if "." in last:  # запросили файл, а его нет — честный 404, а не страница интерфейса
        return JSONResponse({"error": {"code": "NOT_FOUND", "message": "Файл не найден"}}, status_code=404)
    index = dist / "index.html"
    if not index.is_file():
        message = "Интерфейс не собран: выполните npm run build в apps/web"
        return JSONResponse({"error": {"code": "NOT_BUILT", "message": message}}, status_code=503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create_app(
    web_dist: Path | None = None,
    admin_dist: Path | None = None,
    targets: dict[str, tuple[str, str]] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    console: bool | None = None,
    service_key: str | None = None,
) -> Starlette:
    """console — пульт сбоев включён (HW_DEMO_CONSOLE=1); service_key — ключ банка (HW_BANK_SERVICE_KEY)."""
    if console is None:
        console = os.environ.get("HW_DEMO_CONSOLE", "").strip() == "1"
    if service_key is None:
        service_key = os.environ.get("HW_BANK_SERVICE_KEY", "").strip() or None
    web_dist = web_dist or default_web_dist()
    admin_dist = admin_dist or ROOT / "apps" / "admin" / "dist"
    routes_map = targets or upstreams()
    # Прочитать ответ можно сколь угодно долго (поток SSE), а вот соединиться — быстро.
    timeout = httpx.Timeout(connect=5.0, read=None, write=60.0, pool=10.0)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with httpx.AsyncClient(timeout=timeout, transport=transport, follow_redirects=False) as client:
            app.state.client = client
            yield

    async def proxy(request: Request, prefix: str) -> Response:
        upstream, title = routes_map[prefix]
        tail = normalize_tail(request.url.path[len(prefix) :])
        # Клиент не может прислать служебный ключ: его подставляет только сам прокси и только для пульта.
        headers = [(k, v) for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP | {"x-service-key"}]
        if is_service_path(tail):
            if not (console and service_key and prefix in CONSOLE_PREFIXES):
                return not_found()  # к сервису не ходим вообще (Р-37, tc80f)
            headers.append((SERVICE_KEY_HEADER, service_key))
        url = upstream + tail
        if request.url.query:
            url += "?" + request.url.query
        client: httpx.AsyncClient = request.app.state.client
        body = await request.body()
        try:
            req = client.build_request(request.method, url, headers=headers, content=body)
            upstream_resp = await client.send(req, stream=True)
        except httpx.HTTPError:
            message = f"Сервис «{title}» сейчас не отвечает. Попробуйте ещё раз через минуту."
            payload = {"error": {"code": "SERVICE_UNAVAILABLE", "message": message, "details": {"service": title}}}
            return JSONResponse(payload, status_code=502)
        out_headers = [(k, v) for k, v in upstream_resp.headers.multi_items() if k.lower() not in HOP_BY_HOP]
        if upstream_resp.is_stream_consumed:
            # Тело уже прочитано целиком (так отвечают подставные транспорты в тестах) — отдаём как есть.
            await upstream_resp.aclose()
            plain = [(k, v) for k, v in out_headers if k.lower() != "content-encoding"]
            response: Response = Response(upstream_resp.content, status_code=upstream_resp.status_code)
        else:
            if upstream_resp.headers.get("content-type", "").startswith("text/event-stream"):
                out_headers.append(("x-accel-buffering", "no"))  # на случай nginx перед сервером
            plain = out_headers
            response = StreamingResponse(
                upstream_resp.aiter_raw(),  # как пришло, без распаковки и без накопления
                status_code=upstream_resp.status_code,
                background=BackgroundTask(upstream_resp.aclose),
            )
        response.raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in plain]
        if upstream_resp.is_stream_consumed:
            response.raw_headers.append((b"content-length", str(len(upstream_resp.content)).encode("ascii")))
        return response

    async def dispatch(request: Request) -> Response:
        path = request.url.path
        for prefix in routes_map:
            if path == prefix or path.startswith(prefix + "/"):
                return await proxy(request, prefix)
        if request.method not in ("GET", "HEAD"):
            return not_found()
        if path == "/_serve/health":
            return JSONResponse({"status": "ok", "web_built": (web_dist / "index.html").is_file()})
        if (path == "/admin" or path.startswith("/admin/")) and (admin_dist / "index.html").is_file():
            return static_response(admin_dist, path[len("/admin") :])
        return static_response(web_dist, path)

    methods = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    return Starlette(
        routes=[Route("/{path:path}", dispatch, methods=methods)],
        lifespan=lifespan,
        middleware=[Middleware(SecurityHeaders)],
    )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    parser = argparse.ArgumentParser(description="Сборка интерфейса и пересылка к сервисам на одном адресе")
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 — только на сервере за обратным прокси")
    args = parser.parse_args(argv)

    import uvicorn  # из .venv; импорт здесь, чтобы create_app можно было тестировать без запуска сервера

    dist = default_web_dist() / "index.html"
    if not dist.is_file():
        print("Внимание: интерфейс не собран (нет apps/web/dist). Выполните npm run build в apps/web.")
    console = os.environ.get("HW_DEMO_CONSOLE", "").strip() == "1"
    print(f"  пульт сбоев через /bank/api/_service: {'включён' if console else 'выключен (404)'}")
    for prefix, (url, title) in upstreams().items():
        print(f"  {prefix:15} → {title}: {url}")
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

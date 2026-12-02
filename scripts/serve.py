"""Сборка для показа: один адрес отдаёт собранный интерфейс и пересылает запросы к сервисам.

    .venv/Scripts/python.exe scripts/serve.py --port 5173          # обычно его запускает dev.py
    .venv/Scripts/python.exe scripts/serve.py --port 8080 --host 0.0.0.0   # на сервере, за обратным прокси

Что где (apps/common/CONTRACTS.md, раздел 3; решения Р-02 и Р-03):
- /bank/api/…      → банк А     (HW_BANK_URL,     по умолчанию база + 0)
- /agent/api/…     → помощник   (HW_AGENT_URL,    база + 1)
- /bank-b/api/…    → банк Б     (HW_BANK_B_URL,   база + 2)
- /registry/api/…  → реестры    (HW_REGISTRY_URL, база + 3)
- /bank-tz/api/…   → банк из ТЗ (HW_BANK_TZ_URL,  база + 4): имитация API организаторов для оболочки /tz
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
import hashlib
import json
import mimetypes
import os
import posixpath
import sys
import threading
import time
import urllib.parse
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


# Сайт по ссылке: только https и не для поисковиков.
PUBLIC_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"strict-transport-security", b"max-age=31536000"),
    (b"x-robots-tag", b"noindex, nofollow"),
)


class SecurityHeaders:
    """Заголовки безопасности на каждом ответе. Чистый ASGI: поток SSE не копится и не задерживается."""

    def __init__(self, app, public: bool = False) -> None:
        self.app = app
        self.headers = SECURITY_HEADERS + (PUBLIC_HEADERS if public else ())

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                names = {name for name, _ in self.headers} | {b"server"}
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in names]
                message = {**message, "headers": [*headers, *self.headers]}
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
        "/bank-tz/api": (pick(("HW_BANK_TZ_URL",), 4), "Банк из ТЗ"),
    }


# Служебные точки банка (/_service/*: сброс, пульт сбоев, фикстуры, часы). Р-37: через публичный адрес — 404;
# только при включённом пульте (HW_DEMO_CONSOLE=1) прокси пускает к банкам и сам подставляет ключ.
SERVICE_SEGMENT = "_service"
SERVICE_KEY_HEADER = "X-Service-Key"
CONSOLE_PREFIXES = ("/bank/api", "/bank-b/api")
# У помощника пульту открыта одна служебная точка — выключатель (BACKLOG 2.18). Остальное — 404, как и было.
AGENT_PREFIX = "/agent/api"
AGENT_CONSOLE_TAILS = frozenset({"/_service/assistant"})


# До сервиса не дошло ничего: соединение не открылось или не освободилось место в пуле. Повторить можно любой запрос.
NOTHING_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


async def send_once_more(client: httpx.AsyncClient, build: Callable[[], httpx.Request]) -> httpx.Response:
    """Запрос к сервису с одной повторной попыткой. Запрос, который мог дойти (обрыв посреди ответа), повторяется только
    у чтений: второй раз подготовленный платёж был бы вторым документом."""
    request = build()
    try:
        return await client.send(request, stream=True)
    except httpx.TransportError as exc:
        if not isinstance(exc, NOTHING_SENT) and request.method not in ("GET", "HEAD"):
            raise
        return await client.send(build(), stream=True)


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


def static_response(dist: Path, path: str, gzip: bool = False) -> Response:
    found = safe_file(dist, path) if path not in ("", "/") else None
    if found is not None and found.suffix != ".gz":
        headers = {}
        if "/assets/" in found.as_posix():
            headers["Cache-Control"] = "public, max-age=31536000, immutable"  # у файлов сборки хэш в имени
        packed = found.with_name(found.name + ".gz")
        if gzip and packed.is_file():  # сжатые копии кладёт scripts/deploy.py: сайт открывается в разы быстрее
            kind = mimetypes.guess_type(found.name)[0] or "application/octet-stream"
            headers |= {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"}
            return FileResponse(packed, headers=headers, media_type=kind)
        return FileResponse(found, headers=headers)
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if "." in last:  # запросили файл, а его нет — честный 404, а не страница интерфейса
        return JSONResponse({"error": {"code": "NOT_FOUND", "message": "Файл не найден"}}, status_code=404)
    index = dist / "index.html"
    if not index.is_file():
        message = "Интерфейс не собран: выполните npm run build в apps/web"
        return JSONResponse({"error": {"code": "NOT_BUILT", "message": message}}, status_code=503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


# --- Режим «попробуйте сами» (BACKLOG 4.8) -----------------------------------------------------------
# Публичный адрес: закрыто всё служебное, а частота и длина сообщений ограничены до того, как дело дойдёт до модели.
PUBLIC_CLOSED_SEGMENTS = {"_service", "admin"}
PUBLIC_CLOSED_TAILS = {
    "/v1/auth/demo-login",  # общие демо-ИП гостям не нужны: у каждого своя песочница
    "/docs",  # описание точек сервиса снаружи не раздаём
    "/redoc",
    "/openapi.json",
}
PUBLIC_CLOSED_STARTS = ("/v1/operations/",)  # вход для других ИИ (MCP) на сайте закрыт
# Вход сотрудника по паролю (docs/21): с паролями в окружении пульт открыт, но только его точки и только у помощника.
STAFF_PASSWORDS = ("HW_PASSWORD_OPERATOR", "HW_PASSWORD_ANALYST", "HW_PASSWORD_SECURITY", "HW_PASSWORD_ADMIN")
ADMIN_API = "/v1/admin/"
ADDR_HEADER = "X-Client-Addr"  # адрес посетителя — сервисам; присланный из браузера отбрасывается
BODY_MAX = 10 * 1024 * 1024  # больше десяти мегабайт сайт не принимает ни в каком запросе
CHAT_TAILS = ("/v1/chat", "/v1/chat/stream")
GUEST_LOGIN_TAIL = "/v1/auth/guest-login"


@dataclass
class PublicLimits:
    rate_per_min: int = 6  # сообщений помощнику в минуту с одного пропуска
    chat_per_day: int = 60  # сообщений в сутки с одного пропуска
    max_message: int = 1000  # символов в одном сообщении
    max_body: int = 64 * 1024  # байт в теле запроса к помощнику
    guest_logins_per_hour: int = 5  # новых песочниц в час с одного адреса
    trust_forwarded: bool = False  # за обратным прокси брать адрес клиента из X-Forwarded-For

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> PublicLimits:
        source = os.environ if env is None else env

        def num(name: str, default: int) -> int:
            raw = (source.get(name) or "").strip()
            return int(raw) if raw.isdigit() else default

        return cls(
            rate_per_min=num("HW_PUBLIC_RATE_PER_MIN", cls.rate_per_min),
            chat_per_day=num("HW_PUBLIC_CHAT_PER_DAY", cls.chat_per_day),
            max_message=num("HW_PUBLIC_MAX_MESSAGE", cls.max_message),
            max_body=num("HW_PUBLIC_MAX_BODY", cls.max_body),
            guest_logins_per_hour=num("HW_PUBLIC_GUEST_LOGINS_PER_HOUR", cls.guest_logins_per_hour),
            trust_forwarded=(source.get("HW_TRUST_FORWARDED") or "").strip() == "1",
        )


class RateLimiter:
    """Скользящее окно: не больше `limit` событий за `window_s` секунд на ключ. Память — только счётчики."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self.clock = clock
        self.events: dict[tuple[str, float], deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def hit(self, key: str, limit: int, window_s: float) -> bool:
        now = self.clock()
        with self.lock:
            q = self.events[(key, window_s)]
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True


def load_public_texts() -> dict[str, str]:
    try:
        data = json.loads((ROOT / "texts" / "agent.ru.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    section = data.get("public") or {}
    return {k: v for k, v in section.items() if isinstance(v, str)}


PUBLIC_FALLBACK = {
    "rate_limit": "Слишком много сообщений подряд. Подождите минуту.",
    "daily_limit": "На сегодня вопросов гостя достаточно — приходите завтра.",
    "message_too_long": "Сообщение слишком длинное: не больше {max_len} символов.",
    "guest_logins": "Слишком много новых песочниц с одного адреса. Попробуйте позже.",
    "closed": "Этот раздел в режиме «попробуйте сами» закрыт.",
    "body_too_large": "Запрос слишком большой.",
}


def is_public_mode(env: dict[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    return (source.get("HW_PUBLIC") or "").strip() == "1" or (source.get("HW_PROFILE") or "").strip() == "public"


def create_app(
    web_dist: Path | None = None,
    admin_dist: Path | None = None,
    targets: dict[str, tuple[str, str]] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    console: bool | None = None,
    service_key: str | None = None,
    public: bool | None = None,
    staff: bool | None = None,
    limits: PublicLimits | None = None,
    clock: Any = time.monotonic,
) -> Starlette:
    """console — пульт сбоев (HW_DEMO_CONSOLE=1); service_key — ключ банка (HW_BANK_SERVICE_KEY);
    public — режим «попробуйте сами» (HW_PUBLIC=1 или HW_PROFILE=public): пульт и всё служебное закрыты;
    staff — в этом режиме заданы пароли сотрудников (docs/21): пульт банка открыт, вход в него по паролю."""
    if public is None:
        public = is_public_mode()
    if console is None:
        console = os.environ.get("HW_DEMO_CONSOLE", "").strip() == "1"
    if public:
        console = False  # пульт сбоев снаружи не открывается ни при каких настройках
    if staff is None:
        staff = any(len(os.environ.get(name, "").strip()) >= 8 for name in STAFF_PASSWORDS)
    if service_key is None:
        service_key = os.environ.get("HW_BANK_SERVICE_KEY", "").strip() or None
    limits = limits or PublicLimits.from_env()
    limiter = RateLimiter(clock)
    phrases = {**PUBLIC_FALLBACK, **load_public_texts()}

    def limited(code: str, key: str, status: int = 429, **values: Any) -> JSONResponse:
        message = phrases.get(key, PUBLIC_FALLBACK.get(key, "")).format_map(defaultdict(str, values))
        headers = {"Retry-After": "60"} if status == 429 else {}
        # «what» — то же, что «message»: экран чата показывает error.what, иначе вместо «Сообщение слишком длинное»
        # видна ложная причина «Помощник сейчас не подключён» (отчёт 11:39, С8)
        body = {"error": {"code": code, "message": message, "what": message}}
        return JSONResponse(body, status_code=status, headers=headers)

    def client_ip(request: Request) -> str:
        if limits.trust_forwarded:
            # X-Real-IP ставит сам прокси хостинга. В X-Forwarded-For посетитель может дописать что угодно слева,
            # поэтому без X-Real-IP верим только последнему адресу — его добавил ближайший прокси.
            real = request.headers.get("x-real-ip", "").strip()
            forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
            if real or forwarded:
                return (real or forwarded)[:64]
        return request.client.host if request.client else "unknown"

    def who(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        if auth:
            return "t:" + hashlib.sha256(auth.encode("utf-8")).hexdigest()[:24]  # сам пропуск не храним
        return "ip:" + client_ip(request)

    def public_gate(request: Request, prefix: str, tail: str, body: bytes) -> Response | None:
        """Что публичный адрес не пропускает и где ограничивает частоту — до обращения к сервисам."""
        segments = {part.lower() for part in tail.split("/")}
        desk = staff and prefix == AGENT_PREFIX and tail.startswith(ADMIN_API) and "_service" not in segments
        if not desk and segments & PUBLIC_CLOSED_SEGMENTS:
            return not_found()
        if tail.rstrip("/").lower() in PUBLIC_CLOSED_TAILS or tail.lower().startswith(PUBLIC_CLOSED_STARTS):
            return not_found()
        if len(body) > BODY_MAX:
            return limited("BODY_TOO_LARGE", "body_too_large", status=413)
        if prefix.startswith("/bank") and tail.rstrip("/") == GUEST_LOGIN_TAIL and request.method == "POST":
            if not limiter.hit("guest:" + client_ip(request), limits.guest_logins_per_hour, 3600):
                return limited("GUEST_LIMIT", "guest_logins")
        if prefix == "/agent/api" and request.method == "POST" and tail.rstrip("/") in CHAT_TAILS:
            if len(body) > limits.max_body:
                return limited("MESSAGE_TOO_LONG", "message_too_long", status=413, max_len=limits.max_message)
            try:
                message = json.loads(body or b"{}").get("message") or ""
            except (ValueError, AttributeError):
                message = ""
            if isinstance(message, str) and len(message) > limits.max_message:
                return limited("MESSAGE_TOO_LONG", "message_too_long", status=413, max_len=limits.max_message)
            key = who(request)
            if not limiter.hit(key, limits.rate_per_min, 60):
                return limited("RATE_LIMIT", "rate_limit")
            if not limiter.hit(key + ":day", limits.chat_per_day, 86400):
                return limited("DAILY_LIMIT", "daily_limit")
        return None

    web_dist = web_dist or default_web_dist()
    admin_dist = admin_dist or ROOT / "apps" / "admin" / "dist"
    routes_map = targets or upstreams()
    # Прочитать ответ можно сколь угодно долго (поток SSE), а вот соединиться — быстро.
    timeout = httpx.Timeout(connect=5.0, read=None, write=60.0, pool=10.0)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        # простаивающее соединение закрываем раньше сервиса: иначе запрос уходит в закрытое и человек видит 502 (С18)
        # (все три числа названы: без первых двух httpx снимает пределы соединений вовсе)
        limits_idle = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=2.0)
        # Запись (POST, PATCH…) повторить нельзя, поэтому она не должна попасть в соединение, которое сервис уже закрыл:
        # у записи свой клиент без простаивающих соединений — каждый запрос открывает новое (сервисы рядом, это
        # миллисекунда). Полный прогон 01.12: один из 171 сценариев получил 502 «ReadError» на POST помощнику.
        limits_fresh = httpx.Limits(max_connections=100, max_keepalive_connections=0)
        common = {"timeout": timeout, "transport": transport, "follow_redirects": False}
        async with (
            httpx.AsyncClient(limits=limits_idle, **common) as client,
            httpx.AsyncClient(limits=limits_fresh, **common) as fresh,
        ):
            app.state.client = client
            app.state.client_write = fresh
            yield

    async def proxy(request: Request, prefix: str) -> Response:
        upstream, title = routes_map[prefix]
        tail = normalize_tail(request.url.path[len(prefix) :])
        # Клиент не может прислать служебный ключ: его подставляет только сам прокси и только для пульта.
        dropped = HOP_BY_HOP | {"x-service-key", ADDR_HEADER.lower()}
        headers = [(k, v) for k, v in request.headers.items() if k.lower() not in dropped]
        if public:
            headers.append((ADDR_HEADER, client_ip(request)))
        if is_service_path(tail):
            allowed = prefix in CONSOLE_PREFIXES or (prefix == AGENT_PREFIX and tail in AGENT_CONSOLE_TAILS)
            if not (console and service_key and allowed):
                return not_found()  # к сервису не ходим вообще (Р-37, tc80f)
            headers.append((SERVICE_KEY_HEADER, service_key))
        url = upstream + tail
        if request.url.query:
            url += "?" + request.url.query
        reads = request.method in ("GET", "HEAD", "OPTIONS")
        client: httpx.AsyncClient = request.app.state.client if reads else request.app.state.client_write
        body = await request.body()
        if public:
            stop = public_gate(request, prefix, tail, body)
            if stop is not None:
                return stop
        try:
            upstream_resp = await send_once_more(
                client, lambda: client.build_request(request.method, url, headers=headers, content=body)
            )
        except httpx.HTTPError as exc:
            print(f"прокси: {title}: {request.method} {prefix}: {type(exc).__name__}", file=sys.stderr, flush=True)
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

    async def healthz(request: Request) -> Response:
        """Жив ли каждый сервис. Адресов, ключей и настроек здесь нет."""
        client: httpx.AsyncClient = request.app.state.client
        services: dict[str, str] = {}
        for prefix, (upstream, _title) in routes_map.items():
            try:
                resp = await client.get(upstream + "/health", timeout=3.0)
                services[prefix.split("/")[1]] = "ok" if resp.status_code == 200 else "error"
            except httpx.HTTPError:
                services[prefix.split("/")[1]] = "down"
        built = (web_dist / "index.html").is_file()
        ok = built and all(v == "ok" for v in services.values())
        body = {"status": "ok" if ok else "error", "services": services, "web": built}
        return JSONResponse(body, status_code=200 if ok else 503)

    async def dispatch(request: Request) -> Response:
        path = request.url.path
        for prefix in routes_map:
            if path == prefix or path.startswith(prefix + "/"):
                return await proxy(request, prefix)
        if request.method not in ("GET", "HEAD"):
            return not_found()
        if path == "/_serve/health":
            return JSONResponse({"status": "ok", "web_built": (web_dist / "index.html").is_file()})
        if path == "/_serve/config":  # интерфейс узнаёт режим: в «попробуйте сами» — вход гостя вместо демо-ИП
            return JSONResponse({"public": public, "staff": True} if public and staff else {"public": public})
        if path == "/healthz":
            return await healthz(request)
        if path == "/robots.txt":
            return Response("User-agent: *\nDisallow: /\n", media_type="text/plain")
        if path == "/admin" or path.startswith("/admin/"):
            if public and not staff:
                return not_found()  # админ-панель снаружи не отдаётся вовсе
            if (admin_dist / "index.html").is_file():
                return static_response(admin_dist, path[len("/admin") :])
        return static_response(web_dist, path, "gzip" in request.headers.get("accept-encoding", ""))

    methods = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    return Starlette(
        routes=[Route("/{path:path}", dispatch, methods=methods)],
        lifespan=lifespan,
        middleware=[Middleware(SecurityHeaders, public=public)],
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
    public = is_public_mode()
    console = os.environ.get("HW_DEMO_CONSOLE", "").strip() == "1" and not public
    if public:
        lim = PublicLimits.from_env()
        print(f"  режим «попробуйте сами»: служебное закрыто, {lim.rate_per_min} сообщ./мин, {lim.chat_per_day}/сутки")
    print(f"  пульт сбоев через /bank/api/_service: {'включён' if console else 'выключен (404)'}")
    for prefix, (url, title) in upstreams().items():
        print(f"  {prefix:15} → {title}: {url}")
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

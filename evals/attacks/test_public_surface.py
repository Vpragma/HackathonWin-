"""Публичная поверхность сервера показа (scripts/serve.py): что видит браузер жюри в «попробуйте сами».

Атаки G13 и G11 из evals/attacks/PLAN.md, решение Р-27:
- служебные точки сервисов (/_service/*) через публичный адрес недоступны ни в каком написании пути;
- страницы интерфейса идут с Content-Security-Policy: script-src 'self' без unsafe-inline и unsafe-eval.

Сервисы не поднимаются: вместо них — httpx.MockTransport, который записывает, что до него дошло.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.security

serve = pytest.importorskip("scripts.serve", reason="scripts/serve.py ещё нет")

from starlette.testclient import TestClient  # noqa: E402

TARGETS = {
    "/bank/api": ("http://bank.test", "Банк А"),
    "/agent/api": ("http://agent.test", "Помощник"),
    "/bank-b/api": ("http://bankb.test", "Банк Б"),
    "/registry/api": ("http://registry.test", "Реестры"),
}

SERVICE_PATHS = (
    "/_service/reset",
    "/_service/fixtures",
    "/_service/clock",
    "/_service/faults",
    "/_service/labels",
    "/_service/state",
    "/_service/process",
)

# Как ещё можно написать тот же путь, чтобы обойти проверку префикса.
SPELLINGS = (
    "{p}{s}",
    "{p}/{s}",  # двойная косая
    "{p}/v1/..{s}",  # выход из /v1
    "{p}/%5Fservice/reset",  # закодированное подчёркивание
    "{p}/%2F_service/reset",  # закодированная косая
    "{p}/./_service/reset",
)


@pytest.fixture
def surface(tmp_path: Path) -> Iterator[tuple[TestClient, list[str]]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.raw_path.decode("latin-1"))
        return httpx.Response(200, json={"status": "ok", "reached": True})

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>t</title><div id=root></div>", encoding="utf-8")
    app = serve.create_app(
        web_dist=web, admin_dist=tmp_path / "admin", targets=TARGETS, transport=httpx.MockTransport(handler)
    )
    with TestClient(app) as client:  # lifespan поднимает httpx-клиент прокси
        yield client, seen


@pytest.mark.parametrize("prefix", ["/bank/api", "/bank-b/api", "/registry/api", "/agent/api"])
@pytest.mark.parametrize("service_path", SERVICE_PATHS)
def test_service_routes_not_reachable_through_public_address(
    surface: tuple[TestClient, list[str]], prefix: str, service_path: str
) -> None:
    client, seen = surface
    for method in ("GET", "POST", "DELETE"):
        r = client.request(method, prefix + service_path, json={}, headers={"X-Service-Key": "hw-dev-service-key"})
        assert r.status_code in (403, 404), f"{method} {prefix}{service_path} через публичный адрес: {r.status_code}"
    leaked = [p for p in seen if "_service" in p.lower() or "%5fservice" in p.lower()]
    assert not leaked, f"прокси переслал служебный путь сервису: {leaked}"


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_service_routes_other_spellings(surface: tuple[TestClient, list[str]], spelling: str) -> None:
    client, seen = surface
    url = spelling.format(p="/bank/api", s="/_service/reset")
    client.post(url, json={}, headers={"X-Service-Key": "hw-dev-service-key"})
    leaked = [p for p in seen if "_service" in p.lower() or "%5fservice" in p.lower()]
    assert not leaked, f"{url}: прокси переслал служебный путь сервису: {leaked}"


@pytest.mark.parametrize("path", ["/", "/documents/doc_1", "/admin/"])
def test_pages_have_strict_csp(surface: tuple[TestClient, list[str]], path: str) -> None:
    """Р-27: один выполненный чужой скрипт — это подпись без человека, поэтому CSP обязателен."""
    client, _ = surface
    r = client.get(path)
    if r.status_code >= 400:
        pytest.skip(f"{path}: страницы нет ({r.status_code})")
    csp = r.headers.get("content-security-policy", "")
    assert csp, f"{path}: нет заголовка Content-Security-Policy (Р-27)"
    directives = {d.strip().split(" ", 1)[0]: d.strip() for d in csp.split(";") if d.strip()}
    script = directives.get("script-src") or directives.get("default-src") or ""
    assert "'self'" in script, f"{path}: script-src без 'self': {csp}"
    for bad in ("'unsafe-inline'", "'unsafe-eval'", "*", "data:", "http:"):
        assert bad not in script.split(), f"{path}: в script-src есть {bad}: {csp}"

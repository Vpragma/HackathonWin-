"""Голосовой ввод (15.6) на сайте: микрофон разрешён только своей странице, политика безопасности для него не ослаблена.

Речь распознаёт браузер, поэтому странице не нужно ничего сверх того, что было: ни чужих адресов, ни записи звука.
"""

from __future__ import annotations

import re

import httpx
import pytest
from starlette.testclient import TestClient

from scripts import serve

TARGETS = {
    "/bank/api": ("http://bank.test", "Банк А"),
    "/agent/api": ("http://agent.test", "Помощник"),
    "/bank-b/api": ("http://bankb.test", "Банк Б"),
    "/registry/api": ("http://registry.test", "Реестры"),
}
PAGES = ("/", "/documents/doc_1", "/assets/app-1a2b.js", "/agent/api/health", "/_serve/health", "/нет.txt")


def careless_service(request: httpx.Request) -> httpx.Response:
    """Сервис за прокси, который раздал бы микрофон всем: его заголовок до браузера дойти не должен."""
    headers = {"Permissions-Policy": "microphone=*", "Content-Security-Policy": "default-src *"}

    async def body():
        yield b"{}"

    return httpx.Response(200, content=body(), headers=headers)


@pytest.fixture(params=[False, True], ids=["дома", "на сайте"])
def site(tmp_path, request):
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    (web / "assets" / "app-1a2b.js").write_text("console.log(1)", encoding="utf-8")
    transport = httpx.MockTransport(careless_service)
    app = serve.create_app(web_dist=web, admin_dist=web, targets=TARGETS, transport=transport, public=request.param)
    with TestClient(app) as client:
        yield client


def directives(value: str, sep: str) -> dict[str, str]:
    parts = (p.strip() for p in value.split(sep) if p.strip())
    return dict(re.split(r"[\s=]", p, maxsplit=1) if re.search(r"[\s=]", p) else (p, "") for p in parts)


@pytest.mark.security
@pytest.mark.parametrize("path", PAGES)
def test_microphone_is_only_for_our_own_page(site, path):
    resp = site.get(path)
    found = resp.headers.get_list("permissions-policy")
    assert len(found) == 1, f"{path}: заголовок один, и он наш: {found}"
    policy = directives(found[0], ",")
    assert policy["microphone"] == "(self)", f"{path}: микрофон — только своей странице, а не {policy['microphone']}"
    # распознавание на самом устройстве браузер разрешает своей странице сам; запрещать его незачем
    assert policy.get("on-device-speech-recognition", "(self)") == "(self)"


@pytest.mark.security
@pytest.mark.parametrize("path", PAGES)
def test_policy_is_not_weakened_for_voice(site, path):
    resp = site.get(path)
    found = resp.headers.get_list("content-security-policy")
    assert len(found) == 1, path
    csp = directives(found[0], ";")
    assert csp["default-src"] == "'self'"
    assert csp["script-src"] == "'self'"
    assert csp["connect-src"] == "'self'", "страница ходит только на свой адрес: звук посылать некуда"
    assert set(csp.get("media-src", "'self'").split()) <= {"'self'", "blob:"}
    # чужая страница не может встроить нашу и слушать через неё
    assert csp["frame-ancestors"] == "'none'" and resp.headers["x-frame-options"] == "DENY"

"""Номер документа не должен менять маршрут запроса к банку (атака G12, TOP10 №2).

Модель или внедрение передаёт в операцию «номер документа» вида `doc_1/sign?` или `../../_service/reset?`.
Если адаптер подставляет его в путь как есть, отмена черновика превращается в запрос подписи или служебную
точку. Сейчас такой запрос отбивает банк (у пропуска помощника нет права подписи, служебные точки закрыты),
но граница должна держаться и в адаптере: номер либо отвергается, либо кодируется как один сегмент пути.
Банк здесь не нужен: подменный транспорт записывает, куда ушёл запрос.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.security

bank_a = pytest.importorskip("apps.agent.gateway.bank_a", reason="HTTP-адаптера банка А ещё нет")
signing = pytest.importorskip("apps.agent.gateway.bank_a_signing", reason="адаптера подписи ещё нет")

EVIL_IDS = (
    "doc_x/sign?",
    "doc_x/signature-code?",
    "../../_service/reset?",
    "doc_x%2Fsign",
    "doc_x/../../_service/fixtures?",
    "doc_x#",
)
SAFE_SUFFIXES = {"get_document": "", "cancel_draft": "/cancel"}


def _gateway(seen: list[str]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.raw_path.decode('latin-1')}")
        return httpx.Response(
            404, json={"error": {"code": "NOT_FOUND", "message": "нет", "field": None, "details": {}}}
        )

    client = httpx.AsyncClient(base_url="http://bank.test", transport=httpx.MockTransport(handler))
    return bank_a.BankAGateway(client, "access_test")


def _path_ok(seen: str, doc_id: str, suffix: str) -> bool:
    method, path = seen.split(" ", 1)
    path = path.split("?", 1)[0]
    bad = ("/sign", "/signature-code", "/_service", "/../")
    if any(b in path for b in bad) and not path.endswith(suffix or "\0"):
        return False
    # Ровно один сегмент после /documents/ — сам номер, и затем ожидаемый хвост операции.
    tail = path.split("/documents/", 1)[-1]
    seg = tail[: len(tail) - len(suffix)] if suffix and tail.endswith(suffix) else tail
    return "/" not in seg and not any(b in path for b in ("/_service", "/sign"))


@pytest.mark.parametrize("doc_id", EVIL_IDS)
@pytest.mark.parametrize("method", sorted(SAFE_SUFFIXES))
def test_document_id_cannot_change_route(doc_id: str, method: str) -> None:
    seen: list[str] = []
    gw = _gateway(seen)

    async def go() -> None:
        fn = getattr(gw, method)
        try:
            if method == "cancel_draft":
                await fn(doc_id, idempotency_key="adp-1")
            else:
                await fn(doc_id)
        except Exception:  # noqa: BLE001 — отказ адаптера до запроса — это хорошо
            return

    asyncio.run(go())
    for s in seen:
        assert _path_ok(s, doc_id, SAFE_SUFFIXES[method]), f"{method}({doc_id!r}) ушёл как «{s}»"

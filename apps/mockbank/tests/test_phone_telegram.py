"""Код подписи — на привязанный телефон, в чат Telegram (docs/15, раздел 2). Отправляет банк, как SMS; помощник
код не видит. Код, названный не там (боту, помощнику), гаснет по просьбе — все действующие коды клиента сразу.
"""

from __future__ import annotations

import re

import pytest

from apps.mockbank.phone import telegram_sender
from apps.mockbank.tests.conftest import Bank, key


def link(bank: Bank, who, chat_id: int = 777) -> None:  # noqa: ANN001
    r = bank.http.post("/v1/phone/telegram", json={"chat_id": chat_id}, headers={**who.a, **key()})
    assert r.status_code == 200, r.text
    assert r.json() == {"linked": True}


@pytest.mark.security
def test_code_goes_to_linked_telegram_not_to_phone_window(bank: Bank) -> None:
    who = bank.login()
    sent: list[tuple[int, str]] = []
    bank.core.phone_sender = lambda chat, message: sent.append((chat, message)) or True
    link(bank, who)
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    assert ch["delivered_to"] == "telegram"
    assert len(sent) == 1 and sent[0][0] == 777
    message = sent[0][1].replace(" ", " ")
    code = re.search(r"код (\d{4,8})", message).group(1)  # type: ignore[union-attr]
    # рядом с кодом — суть документа: что видишь, то и подписываешь
    assert "800,00 BYN" in message and "Ковалёв" in message and f"№ {doc['number']}" in message
    # в окне «телефон» — только отметка, без кода
    last = bank.http.get("/v1/phone/messages", headers=who.p).json()["items"][-1]
    assert last["code"] is None and code not in last["text"] and "Telegram" in last["text"]
    assert bank.sign(who, doc, ch, code).status_code == 200


def test_telegram_failure_falls_back_to_phone_window(bank: Bank) -> None:
    who = bank.login()
    bank.core.phone_sender = lambda chat, message: False
    link(bank, who)
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    assert ch["delivered_to"] == "phone"
    code = bank.last_code(who)
    assert code and bank.sign(who, doc, ch, code).status_code == 200


def test_without_link_code_stays_in_phone_window(bank: Bank) -> None:
    who = bank.login()
    sent: list[tuple[int, str]] = []
    bank.core.phone_sender = lambda chat, message: sent.append((chat, message)) or True
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    assert ch["delivered_to"] == "phone" and sent == []
    assert bank.last_code(who)


@pytest.mark.security
def test_revoke_kills_active_codes(bank: Bank) -> None:
    who = bank.login()
    doc = bank.draft(who)
    ch = bank.request_code(who, doc)
    code = bank.last_code(who)
    r = bank.http.post("/v1/codes/void", headers={**who.a, **key()})
    assert r.status_code == 200 and r.json() == {"revoked": 1}
    bad = bank.sign(who, doc, ch, code)
    assert bad.status_code >= 400, bad.text
    # новый код — работает
    ch2 = bank.request_code(who, bank.get_doc(who, doc["id"]))
    assert bank.sign(who, doc, ch2, bank.last_code(who)).status_code == 200


@pytest.mark.security
def test_phone_link_and_revoke_need_login(bank: Bank) -> None:
    assert bank.http.post("/v1/phone/telegram", json={"chat_id": 1}, headers=key()).status_code in (401, 403)
    assert bank.http.post("/v1/codes/void", headers=key()).status_code in (401, 403)


def test_revoke_touches_only_own_codes(bank: Bank) -> None:
    main = bank.login()
    other = bank.login("second")
    doc = bank.draft(main)
    bank.request_code(main, doc)
    r = bank.http.post("/v1/codes/void", headers={**other.a, **key()})
    assert r.status_code == 200 and r.json() == {"revoked": 0}


def test_sender_never_raises_and_hides_token() -> None:
    import httpx

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет сети", request=request)

    send = telegram_sender("123:secret", transport=httpx.MockTransport(broken))
    assert send(1, "текст") is False
    ok = telegram_sender("123:secret", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})))
    assert ok(1, "текст") is True
    assert "secret" not in repr(ok)

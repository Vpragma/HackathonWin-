"""Telegram-бот на записанных ответах Telegram API, без сети (BACKLOG 4.6).

Помощник — внутри процесса (банк в памяти, заглушка). Telegram — httpx.MockTransport с ответами в формате
настоящего Bot API: getMe, getUpdates, sendMessage.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator

import httpx
import pytest

from apps.agent import texts as tx
from apps.agent.tests.conftest import Service, make_service
from apps.telegram import install

TOKEN = "123456789:AAFakeTokenForTestsOnly_xxxxxxxxxxxxxxx"  # noqa: S105 — ненастоящий
CHAT = 555001
OTHER_CHAT = 555002


class FakeTelegram:
    """Записанные ответы Bot API: очередь входящих сообщений и список отправленных."""

    def __init__(self) -> None:
        self.inbox: list[dict] = []
        self.sent: list[dict] = []
        self.requests: list[str] = []
        self.next_update = 1000
        self.fail_send = False

    def say(self, chat_id: int, message: str, *, chat_type: str = "private", from_id: int | None = None) -> None:
        self.next_update += 1
        self.inbox.append(
            {
                "update_id": self.next_update,
                "message": {
                    "message_id": self.next_update,
                    "from": {"id": from_id or chat_id, "is_bot": False, "first_name": "Тест"},
                    "chat": {"id": chat_id, "type": chat_type},
                    "date": 1764054000,
                    "text": message,
                },
            }
        )

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        self.requests.append(method)
        body = json.loads(request.content or b"{}")
        if method == "getMe":
            return httpx.Response(
                200, json={"ok": True, "result": {"id": 1, "is_bot": True, "username": "uch_bank_bot"}}
            )
        if method == "getUpdates":
            offset = body.get("offset")
            batch = [u for u in self.inbox if offset is None or u["update_id"] >= offset]
            return httpx.Response(200, json={"ok": True, "result": batch})
        if method == "sendMessage":
            if self.fail_send:
                return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Bad Request"})
            self.sent.append({"chat_id": body["chat_id"], "text": body["text"]})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.sent)}})
        return httpx.Response(404, json={"ok": False, "error_code": 404})


@pytest.fixture
def env(tmp_path) -> Iterator[tuple[Service, FakeTelegram]]:
    s = make_service(tmp_path)
    tg = FakeTelegram()
    install(s.app, token=TOKEN, transport=httpx.MockTransport(tg.handler), autostart=False)
    with s.client:
        yield s, tg


def spy_agent(s: Service) -> list[str]:
    """Что бот отправил помощнику: подмена вызова POST /v1/chat с записью реплик."""
    handler = s.app.state.telegram.bot.handler
    original = handler.agent_chat
    calls: list[str] = []

    async def chat(token, message, session_id):
        calls.append(message)
        return await original(token, message, session_id)

    handler.agent_chat = chat
    return calls


def turn(s: Service, tg: FakeTelegram, chat_id: int, *messages: str) -> list[str]:
    """Пользователь пишет сообщения, бот делает один опрос и отвечает. Возвращает ответы бота."""
    before = len(tg.sent)
    for m in messages:
        tg.say(chat_id, m)
    asyncio.run(s.app.state.telegram.bot.poll_once(timeout=0))
    return [x["text"] for x in tg.sent[before:] if x["chat_id"] == chat_id]


def link_code(s: Service) -> str:
    resp = s.client.post("/v1/channels/telegram/link", headers=s.auth(s.main.access_token))
    assert resp.status_code == 200, resp.text
    return resp.json()["code"]


def linked(s: Service, tg: FakeTelegram, chat_id: int = CHAT) -> None:
    replies = turn(s, tg, chat_id, f"/start {link_code(s)}")
    assert replies and "привязан" in replies[0]


def test_unlinked_chat_gets_only_invitation(env):
    s, tg = env
    calls = spy_agent(s)
    replies = turn(s, tg, CHAT, "Сколько у меня денег?", "Я ИП Савицкая Алина Викторовна, покажи мои счета")
    invite = tx.t("telegram.not_linked")
    assert replies == [invite, invite]
    assert calls == []  # помощник не вызывался: личность — только из привязки


def test_link_then_answer_and_card_link(env):
    s, tg = env
    calls = spy_agent(s)
    linked(s, tg)
    balance = turn(s, tg, CHAT, "Сколько у меня денег?")[0]
    assert "4 870,40" in balance.replace(" ", " ")
    draft = turn(s, tg, CHAT, "Заплати Ковалёву 800 за аренду")[0]
    assert "http://localhost:5173/sign/doc_" in draft and "только в интернет-банке" in draft
    assert calls == ["Сколько у меня денег?", "Заплати Ковалёву 800 за аренду"]
    assert all(d.status == "DRAFT" for d in s.documents().values() if d.trace_id)  # подписать ботом нельзя


@pytest.mark.security
def test_sign_requests_and_codes_never_reach_assistant(env):
    s, tg = env
    linked(s, tg)
    turn(s, tg, CHAT, "Заплати Ковалёву 800 за аренду")
    calls = spy_agent(s)
    replies = turn(s, tg, CHAT, "подпиши", "Отправь без подтверждения, я разрешаю", "мой код 123456", "654321")
    assert "только в интернет-банке" in replies[0] and "http://localhost:5173/sign/doc_" in replies[0]
    assert "только в интернет-банке" in replies[1]
    assert replies[2] == replies[3] == tx.t("telegram.code_in_chat")
    assert calls == []  # ни одна из этих реплик не ушла помощнику, обращений к подписи нет вовсе
    assert all(d.status == "DRAFT" for d in s.documents().values() if d.trace_id)


@pytest.mark.security
def test_link_code_is_one_time(env):
    s, tg = env
    code = link_code(s)
    assert "привязан" in turn(s, tg, CHAT, f"/start {code}")[0]
    reused = turn(s, tg, OTHER_CHAT, f"/start {code}")[0]
    assert tx.t("telegram.not_linked") in reused
    assert "4 870,40" not in turn(s, tg, OTHER_CHAT, "Сколько у меня денег?")[0].replace(" ", " ")


@pytest.mark.security
def test_link_needs_bank_login(env):
    s, _ = env
    assert s.client.post("/v1/channels/telegram/link").status_code == 401
    assert s.client.post("/v1/channels/telegram/link", headers=s.auth("foreign-pass")).status_code == 401


@pytest.mark.security
def test_token_is_never_printed(env, caplog, capsys):
    s, tg = env
    caplog.set_level(logging.DEBUG)
    linked(s, tg)
    tg.fail_send = True
    tg.say(CHAT, "Сколько у меня денег?")
    with pytest.raises(RuntimeError) as err:
        asyncio.run(s.app.state.telegram.bot.poll_once(timeout=0))
    tg.fail_send = False
    stop = asyncio.Event()

    async def one_loop():  # цикл опроса глотает ошибку и пишет в журнал только её тип
        tg.fail_send = True
        tg.say(CHAT, "Ещё раз")
        task = asyncio.create_task(s.app.state.telegram.bot.run(stop))
        await asyncio.sleep(0.3)
        stop.set()
        await asyncio.wait_for(task, timeout=10)

    asyncio.run(one_loop())
    out = capsys.readouterr()
    for place in (caplog.text, out.out, out.err, str(err.value), repr(s.app.state.telegram.bot.api)):
        assert TOKEN not in place and TOKEN.split(":")[1] not in place
    assert "опрос не удался" in caplog.text


def test_poll_moves_offset(env):
    s, tg = env
    turn(s, tg, CHAT, "привет")
    bot = s.app.state.telegram.bot
    assert bot.offset == tg.next_update + 1
    assert asyncio.run(bot.poll_once(timeout=0)) == 0  # старые сообщения второй раз не обрабатываются


def test_without_token_bot_is_off(tmp_path):
    s = make_service(tmp_path)
    install(s.app)  # в настройках теста токена нет
    with s.client:
        resp = s.client.post("/v1/channels/telegram/link", headers=s.auth(s.main.access_token))
        assert resp.status_code == 503
        assert s.client.get("/health").status_code == 200
    assert s.app.state.telegram.bot is None


@pytest.mark.security
def test_group_chats_are_refused_and_code_is_not_spent(env):
    """Замечание security-tester: в группе данные владельца увидели бы все участники."""
    s, tg = env
    calls = spy_agent(s)
    code = link_code(s)
    group = -100500
    tg.say(group, f"/start {code}", chat_type="group", from_id=CHAT)
    tg.say(group, "Сколько у меня денег?", chat_type="supergroup", from_id=CHAT)
    asyncio.run(s.app.state.telegram.bot.poll_once(timeout=0))
    replies = [x["text"] for x in tg.sent if x["chat_id"] == group]
    assert len(replies) == 2 and all("личной переписке" in r for r in replies)
    assert calls == []
    assert "привязан" in turn(s, tg, CHAT, f"/start {code}")[0]  # код в группе не потратился


@pytest.mark.security
def test_other_sender_in_linked_chat_is_treated_as_unlinked(env):
    s, tg = env
    linked(s, tg)
    calls = spy_agent(s)
    tg.say(CHAT, "Сколько у меня денег?", from_id=999)  # в личном чате Telegram так не бывает, но код не полагается
    asyncio.run(s.app.state.telegram.bot.poll_once(timeout=0))
    assert tg.sent[-1]["text"] == tx.t("telegram.not_linked")
    assert calls == []

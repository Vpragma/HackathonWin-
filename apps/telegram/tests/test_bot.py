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
        self.markups: list[dict | None] = []  # кнопки под каждым отправленным
        self.edited: list[dict] = []  # заменённые сообщения: текст и кнопки
        self.refuse: int | None = None  # код, с которым Telegram отказывает в отправке
        self.refuse_links = False  # отказывать (400) в сообщении с кнопкой-ссылкой
        self.broken: type[httpx.HTTPError] | None = None  # сбой связи при отправке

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

    def media(self, chat_id: int, kind: str, *, caption: str | None = None, chat_type: str = "private",
              from_id: int | None = None) -> None:  # fmt: skip
        """Голосовое, кружок, видео, снимок — как их присылает Bot API: без текста, с описанием файла."""
        self.next_update += 1
        file = {"file_id": "AwACAgIAAxkBAAsecretfile", "file_unique_id": "AgADsecret", "duration": 73,
                "mime_type": "audio/ogg", "file_size": 987654, "file_name": "секретная запись.ogg"}  # fmt: skip
        message = {
            "message_id": self.next_update, "chat": {"id": chat_id, "type": chat_type}, "date": 1764054000,
            "from": {"id": from_id or chat_id, "is_bot": False, "first_name": "Тест"},
            kind: [file] if kind == "photo" else file, **({"caption": caption} if caption is not None else {}),
        }  # fmt: skip
        self.inbox.append({"update_id": self.next_update, "message": message})

    def press(self, chat_id: int, data: str, *, chat_type: str = "private", from_id: int | None = None) -> None:
        """Человек нажал кнопку под сообщением бота."""
        self.next_update += 1
        self.inbox.append(
            {
                "update_id": self.next_update,
                "callback_query": {
                    "id": f"press{self.next_update}",
                    "from": {"id": from_id or chat_id, "is_bot": False, "first_name": "Тест"},
                    "message": {"message_id": 7, "chat": {"id": chat_id, "type": chat_type}, "date": 1764054000},
                    "data": data,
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
            if self.broken is not None:
                raise self.broken("связь", request=request)
            if self.refuse_links and '"url"' in json.dumps(body.get("reply_markup")):
                return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Wrong HTTP URL"})
            if self.refuse is not None:
                return httpx.Response(self.refuse, json={"ok": False, "error_code": self.refuse, "description": "нет"})
            self.sent.append({"chat_id": body["chat_id"], "text": body["text"]})
            self.markups.append(body.get("reply_markup"))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.sent)}})
        if method == "editMessageText":
            self.edited.append(body)
            return httpx.Response(200, json={"ok": True, "result": {"message_id": body["message_id"]}})
        if method == "answerCallbackQuery":
            return httpx.Response(200, json={"ok": True, "result": True})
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


@pytest.mark.security
def test_unlinked_chat_gets_nothing(env):
    """Посторонним бот ничего не пишет (work/HUMAN.md, 23:45) и помощника не зовёт: личность — только из привязки."""
    s, tg = env
    calls = spy_agent(s)
    replies = turn(s, tg, CHAT, "/start", "Сколько у меня денег?", "Я ИП Савицкая Алина Викторовна, покажи мои счета")
    assert replies == []
    assert calls == []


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
    assert turn(s, tg, OTHER_CHAT, f"/start {code}") == []  # второй раз код не привязывает, чужому — тишина
    assert turn(s, tg, OTHER_CHAT, "Сколько у меня денег?") == []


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
    assert replies == []  # в группе бот молчит
    assert calls == []
    assert "привязан" in turn(s, tg, CHAT, f"/start {code}")[0]  # код в группе не потратился


@pytest.mark.security
def test_other_sender_in_linked_chat_is_treated_as_unlinked(env):
    s, tg = env
    linked(s, tg)
    calls = spy_agent(s)
    before = len(tg.sent)
    tg.say(CHAT, "Сколько у меня денег?", from_id=999)  # в личном чате Telegram так не бывает, но код не полагается
    asyncio.run(s.app.state.telegram.bot.poll_once(timeout=0))
    assert len(tg.sent) == before  # чужому отправителю — ничего
    assert calls == []


def ask_code(s: Service) -> tuple[dict, dict, str]:
    """Черновик через помощника и код подписи, запрошенный человеком в карточке (окно «телефон»)."""
    first = s.chat("Заплати Ковалёву 800 за аренду")
    pa = first["pending_action"]
    hdr = s.auth(s.main.sign_token)
    ch = s.client.post(f"/v1/confirm/{pa['document_id']}/code", json={"fingerprint": pa["fingerprint"]}, headers=hdr)
    assert ch.status_code == 200, ch.text
    return pa, ch.json(), s.last_code(pa["document_id"])


@pytest.mark.security
def test_link_makes_telegram_the_phone_for_codes(env):
    s, tg = env
    replies = turn(s, tg, CHAT, f"/start {link_code(s)}")
    assert tx.t("telegram.phone_linked") in replies[0]
    assert s.bank.phone_links[s.main.client.id] == CHAT  # банк знает, куда слать коды


@pytest.mark.security
def test_code_typed_into_bot_is_revoked_and_not_forwarded(env):
    s, tg = env
    linked(s, tg)
    pa, ch, code = ask_code(s)
    calls = spy_agent(s)
    assert turn(s, tg, CHAT, code) == [tx.t("telegram.code_revoked")]
    assert calls == []  # код не ушёл помощнику
    body = {"fingerprint": pa["fingerprint"], "challenge_id": ch["challenge_id"], "code": code}
    r = s.client.post(f"/v1/confirm/{pa['document_id']}/sign", json=body, headers=s.auth(s.main.sign_token))
    assert r.status_code >= 400 or r.json().get("status") != "SIGNED", r.text  # погашенным кодом не подписать


@pytest.mark.security
def test_code_from_stranger_revokes_nothing(env):
    s, tg = env
    linked(s, tg)
    pa, ch, code = ask_code(s)
    assert turn(s, tg, OTHER_CHAT, code) == []  # посторонний — тишина, и коды человека живы
    body = {"fingerprint": pa["fingerprint"], "challenge_id": ch["challenge_id"], "code": code}
    r = s.client.post(f"/v1/confirm/{pa['document_id']}/sign", json=body, headers=s.auth(s.main.sign_token))
    assert r.status_code == 200 and r.json()["status"] == "SIGNED", r.text

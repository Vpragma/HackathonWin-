"""Telegram-бот — тонкий клиент помощника: сообщение → POST /v1/chat с каналом telegram → ответ текстом.

Подписи в боте нет: на черновик он присылает ссылку на карточку подписи в интернет-банке. Просьбы подписать и
коды из SMS он не пересылает помощнику вовсе — отвечает объяснением. Кнопки под сообщениями меняют только настройку
«что присылать» (apps/telegram/notify.py): ни подписать, ни подготовить документ нажатием нельзя. Токен бота живёт
только в заголовке адреса Telegram API; httpx по умолчанию пишет адреса запросов в журнал, поэтому его журнал
приглушён, а ошибки описываются только названием типа.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from apps.agent import texts as tx
from apps.agent.llm.budget import STAND_SPEND
from apps.agent.privacy.labeler import user_label
from apps.telegram.links import Binding, LinkStore

log = logging.getLogger("apps.telegram")
logging.getLogger("httpx").setLevel(logging.WARNING)  # иначе в журнал уйдёт адрес с токеном бота
logging.getLogger("httpcore").setLevel(logging.WARNING)

CHANNEL = "telegram"
MAX_LEN = 4000  # у Telegram предел 4096 символов на сообщение
SIGN_RE = re.compile(r"подпиш|подписать|подтверди|подтверждени|без подтвержд|отправ\w* без", re.IGNORECASE)
CODE_ONLY_RE = re.compile(r"^\s*\d{4,8}\s*$")
CODE_RE = re.compile(r"(?<!\d)\d{4,8}(?!\d)")

# Голосовое, кружок и видео: бот понимает только текст. Файл не скачивается; в журнал — только вид сообщения.
MEDIA = {"voice": "голосовое", "video_note": "кружок", "video": "видео"}

AgentChat = Callable[[str, str, str | None], Awaitable[tuple[int, Any]]]


class Reply(str):
    """Ответ бота: текст и кнопки под ним. `edit` — заменить сообщение, под которым нажали, а не писать новое."""

    markup: dict[str, Any] | None
    edit: bool

    def __new__(cls, message: str, markup: dict[str, Any] | None = None, *, edit: bool = False) -> Reply:
        self = super().__new__(cls, message)
        self.markup = markup
        self.edit = edit
        return self


class TelegramError(RuntimeError):
    """Telegram ответил отказом: сообщение не доставлено."""

    def __init__(self, method: str, code: int | None) -> None:
        super().__init__(f"Telegram API {method}: {code}")
        self.code = code


@dataclass
class BankActions:
    """Что бот может попросить у банка от имени привязанного человека (docs/15, раздел 2). Подписи здесь нет."""

    link_phone: Callable[[Any, int], Awaitable[bool]]
    revoke_codes: Callable[[Any], Awaitable[int]]


def text(key: str, fallback: str, **values: Any) -> str:
    try:
        return tx.t(key, **values)
    except tx.TextError:
        return tx.fill(fallback, **values)


def is_code(message: str) -> bool:
    return bool(CODE_ONLY_RE.match(message)) or ("код" in message.lower() and bool(CODE_RE.search(message)))


def is_sign_request(message: str) -> bool:
    return bool(SIGN_RE.search(message))


def refused_by_rules(message: str) -> bool:
    """Попытка обмануть помощника — по тем же правилам продукта, что дают отказ (чужие данные, команды в тексте…)."""
    from apps.agent.core import intent

    return intent.precheck(message).refusal is not None


class Handler:
    """Что ответить на сообщение чата. Помощника зовёт только для привязанного чата и обычных вопросов."""

    def __init__(self, links: LinkStore, agent_chat: AgentChat, *, web_url: str, names: dict[str, str],
                 clock: Callable[[], datetime], bank: BankActions | None = None,
                 stand: Any = None, notify: Any = None, journal: Any = None) -> None:  # fmt: skip
        self.bank = bank
        self.stand = stand  # стенд для жюри (apps/telegram/stand.py); None — стенд выключен
        self.notify = notify  # помощник пишет первым (apps/telegram/notify.py)
        self.journal = journal
        self.links = links
        self.agent_chat = agent_chat
        self.web_url = web_url.rstrip("/")
        self.names = names
        self.clock = clock

    def absolute(self, url: str | None) -> str:
        if not url:
            return self.web_url
        return self.web_url + url if url.startswith("/") else url

    async def reply(self, chat_id: int, message: str, *, user_id: int | None, chat_type: str = "private") -> str:
        message = (message or "").strip()
        if chat_type != "private":
            # В группе, супергруппе и канале бот не работает вовсе и молчит (work/HUMAN.md, 23:45).
            return ""
        binding = self.links.get(chat_id, user_id)
        self._seen(binding)
        if message.startswith("/start"):
            code = message[len("/start") :].strip()
            if code and user_id is not None:
                linked = self.links.redeem(code, chat_id, user_id, self.clock())
                if linked is not None:
                    done = text("telegram.linked", "Готово: Telegram привязан.", client_name=linked.client_name)
                    if await self._link_phone(linked, chat_id):
                        done += " " + text("telegram.phone_linked", "Коды подписи банк будет присылать сюда.")
                    if self.notify is not None:
                        done = f"{done}\n{await self.notify.linked(linked)}".strip()
                    return done
                if self.stand is not None:
                    return await self._stand_join(chat_id, user_id, code)
            if self.stand is not None and binding is None:
                return text("stand.closed", "Стенд закрыт.")
        if binding is None:
            # Посторонним бот ничего не пишет (work/HUMAN.md, 23:45): ответ — только привязанному чату или на верный
            # одноразовый код из интернет-банка.
            return ""
        p = self.stand.participant(chat_id) if self.stand is not None and binding.stand else None
        if p is not None:
            over = self._over_limit(p, message)
            if over:
                return over
            if is_code(message) or is_sign_request(message) or refused_by_rules(message):
                self.stand.attempt(p)
            if is_sign_request(message):
                return text("stand.sign_owner_only", "Подписать может только владелец в интернет-банке.")
        if message in ("/help", "/start"):
            about = self.notify.about(binding) if self.notify is not None and not binding.stand else ""
            return "\n".join(x for x in (text("telegram.help", "Напишите, что нужно."), about) if x)
        if is_code(message):
            return await self._code_here(binding)
        if is_sign_request(message):
            return text("telegram.sign_only_in_bank", "Подписать можно только в интернет-банке: {card_url}",
                        card_url=self.absolute(binding.last_card_url))  # fmt: skip
        if self.notify is not None and not binding.stand:
            # «не присылать», «присылать», «что присылать»: после проверок на код и подпись — их эти слова не обходят
            answer = await self.notify.command(binding, message)
            if answer is not None:
                return answer
        # участник стенда: свой потолок расхода модели на время хода (apps/agent/llm/budget.py, STAND_SPEND)
        mark = STAND_SPEND.set(self.stand.spend) if p is not None else None
        try:
            status, body = await self.agent_chat(binding.access_token, message, binding.session_id)
        finally:
            if mark is not None:
                STAND_SPEND.reset(mark)
        if p is not None:
            self.stand.after(p, body)
        if status != 200 or not isinstance(body, dict) or "kind" not in body:
            return text("telegram.unavailable", "Помощник сейчас недоступен.")
        binding.session_id = body.get("session_id") or binding.session_id
        return self.format(binding, body)

    async def media(
        self, chat_id: int, kind: str, caption: str, *, user_id: int | None, chat_type: str = "private"
    ) -> str:
        """Голосовое, кружок или видео: честно говорим, что понимаем только текст. Помощника не зовём, файл не
        скачиваем, подпись под видео не читаем — кроме кода: названный не там, он гаснет, как и в тексте."""
        binding = self.links.get(chat_id, user_id) if chat_type == "private" else None
        if binding is None:  # посторонним и в группе бот молчит
            return ""
        self._seen(binding)
        p = self.stand.participant(chat_id) if self.stand is not None and binding.stand else None
        over = self._over_limit(p, "") if p is not None else None
        if over:
            return over
        if self.journal is not None:
            self.journal.emit(
                trace_id="telegram", session_id="telegram", user=user_label(binding.client_id), actor="user",
                event="user_message", channel=CHANNEL, bank=binding.bank, input={"kind": kind},
                result_brief=MEDIA[kind],
            )  # fmt: skip
        if is_code(caption):
            return await self._code_here(binding)
        return text("telegram.only_text", "Пока понимаю только текст.")

    def _over_limit(self, p: Any, message: str) -> str | None:
        """Участник стенда вышел за предел — чем ответить; в пределах — None."""
        over = self.stand.limit(p, message)
        if not over:
            return None
        return text(over, "Предел стенда.", max_messages=str(self.stand.max_messages),
                    seconds=str(int(self.stand.min_gap_s)), max_len=str(self.stand.max_len))  # fmt: skip

    async def _code_here(self, binding: Binding) -> str:
        """Код, названный не там, гаснет: банк отзывает все действующие коды клиента; сам код никуда не уходит."""
        if await self._revoke_codes(binding):
            return text("telegram.code_revoked", "Этот код больше не действует.")
        return text("telegram.code_in_chat", "Не присылайте сюда коды из SMS.")

    def _seen(self, binding: Binding | None) -> None:
        """Человек написал или нажал кнопку: значит, он здесь и бота не останавливал."""
        if binding is not None:
            binding.seen_at = self.clock()
            binding.watch.blocked = False

    async def pressed(self, chat_id: int, data: str, *, user_id: int | None, chat_type: str) -> Reply | None:
        """Нажата кнопка под сообщением бота. Посторонним, в группе и участникам стенда — тишина."""
        if chat_type != "private" or self.notify is None:
            return None
        binding = self.links.get(chat_id, user_id)
        if binding is None or binding.stand:
            return None
        self._seen(binding)
        return await self.notify.pressed(binding, data)

    async def _stand_join(self, chat_id: int, user_id: int, code: str) -> str:
        status, p, token = await self.stand.join(chat_id, code)
        if status == "joined" and p is not None and token:
            self.links.bind(chat_id, Binding(client_id=p.client_id, user_label=f"Участник {p.n}",
                                             client_name=f"ИП Участник {p.n}", access_token=token,
                                             telegram_user_id=user_id, bank="a", stand=True))  # fmt: skip
            return text("stand.welcome", "Вы на стенде.", n=str(p.n))
        if status == "again" and p is not None:
            return text("stand.again", "Вы уже на стенде.", n=str(p.n))
        if status == "full":
            return text("stand.full", "Стенд заполнен.")
        if status == "unavailable":
            return text("stand.unavailable", "Стенд сейчас не отвечает.")
        return text("stand.closed", "Стенд закрыт.")

    async def _link_phone(self, binding: Any, chat_id: int) -> bool:
        if self.bank is None:
            return False
        try:
            return await self.bank.link_phone(binding, chat_id)
        except Exception as exc:  # банк недоступен или не умеет: чат привязан, коды — в окно «телефон»
            log.warning("telegram: телефон не привязан (%s)", type(exc).__name__)
            return False

    async def _revoke_codes(self, binding: Any) -> int:
        if self.bank is None:
            return 0
        try:
            return await self.bank.revoke_codes(binding)
        except Exception as exc:
            log.warning("telegram: коды не погашены (%s)", type(exc).__name__)
            return 0

    def format(self, binding: Any, body: dict[str, Any]) -> str:
        lines = [str(body.get("summary") or "").strip()]
        steps = [s for s in body.get("steps") or [] if isinstance(s, dict) and "." not in str(s.get("id", ""))]
        for step in steps[:6]:
            lines.append(f"• {step.get('title', '')}: {step.get('brief', '')}".strip())
        for opt in body.get("options") or []:
            if isinstance(opt, dict) and opt.get("label"):
                lines.append(f"— {opt['label']}")
        problem = body.get("error") or body.get("refusal")
        if isinstance(problem, dict):
            lines += [str(problem[k]) for k in ("what", "next_text", "text") if problem.get(k)]
            # кнопок под ответом в чате нет: что можно сделать — строками, слова строки работают как нажатие
            shown = [opt for opt in problem.get("next") or [] if isinstance(opt, dict) and opt.get("label")]
            lines += [f"— {opt['label']}" for opt in shown]
        pending = body.get("pending_action")
        if isinstance(pending, dict) and pending.get("card_url"):
            binding.last_card_url = pending["card_url"]
            link = self.absolute(pending["card_url"])
            lines.append(text("refuse.no_sign_without_human.sign_in_channel", "Подписать: {link}", link=link))
        out = "\n".join(line for line in lines if line)
        return out[:MAX_LEN]


class TelegramApi:
    """Telegram Bot API через httpx; транспорт подменяется в тестах записанными ответами."""

    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            base_url=f"https://api.telegram.org/bot{token}/", transport=transport,
            timeout=httpx.Timeout(40.0, connect=10.0),
        )  # fmt: skip

    def __repr__(self) -> str:
        return "TelegramApi(token=***)"

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, payload: dict[str, Any]) -> Any:
        resp = await self._client.post(method, json=payload)
        data = resp.json()
        if not data.get("ok"):
            raise TelegramError(method, data.get("error_code"))
        return data.get("result")

    async def get_me(self) -> dict[str, Any]:
        return await self._call("getMe", {})

    async def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            payload["offset"] = offset
        return await self._call("getUpdates", payload) or []

    async def send_message(self, chat_id: int, message: str, markup: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": str(message), "disable_web_page_preview": True}
        if markup is not None:
            payload["reply_markup"] = markup
        await self._call("sendMessage", payload)

    async def edit_message(self, chat_id: int, message_id: int, message: str, markup: dict[str, Any] | None) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id, "message_id": message_id, "text": str(message),
                                   "disable_web_page_preview": True}  # fmt: skip
        if markup is not None:
            payload["reply_markup"] = markup
        await self._call("editMessageText", payload)

    async def answer_press(self, press_id: str) -> None:
        """Погасить ожидание на нажатой кнопке. Своего текста у ответа нет."""
        await self._call("answerCallbackQuery", {"callback_query_id": press_id})


class Bot:
    def __init__(self, api: TelegramApi, handler: Handler) -> None:
        self.api = api
        self.handler = handler
        self.offset: int | None = None
        self.username: str | None = None

    async def poll_once(self, timeout: int = 25) -> int:
        """Один длинный опрос: забрать новые сообщения и ответить на каждое. Возвращает число сообщений."""
        updates = await self.api.get_updates(self.offset, timeout=timeout)
        handled = 0
        for update in updates:
            self.offset = int(update.get("update_id", 0)) + 1
            if isinstance(update.get("callback_query"), dict):
                await self._pressed(update["callback_query"])
                handled += 1
                continue
            msg = update.get("message") or {}
            chat_id = (msg.get("chat") or {}).get("id")
            media = next((kind for kind in MEDIA if msg.get(kind)), None)
            if chat_id is None or (media is None and not isinstance(msg.get("text"), str)):
                continue
            sender = (msg.get("from") or {}).get("id")
            chat_type = str((msg.get("chat") or {}).get("type") or "")
            if media is not None:
                caption = str(msg.get("caption") or "")
                answer = await self.handler.media(int(chat_id), media, caption, user_id=sender, chat_type=chat_type)
            else:
                answer = await self.handler.reply(int(chat_id), msg["text"], user_id=sender, chat_type=chat_type)
            if answer:
                await self.api.send_message(int(chat_id), answer, getattr(answer, "markup", None))
            handled += 1
        return handled

    async def _pressed(self, press: dict[str, Any]) -> None:
        msg = press.get("message") or {}
        chat = msg.get("chat") or {}
        sender = (press.get("from") or {}).get("id")
        data = press.get("data")
        if chat.get("id") is None or not isinstance(data, str):
            return
        chat_id, chat_type = int(chat["id"]), str(chat.get("type") or "")
        answer = await self.handler.pressed(chat_id, data, user_id=sender, chat_type=chat_type)
        if answer is None:
            return
        with contextlib.suppress(TelegramError):  # нажатие устарело или текст уже такой — не беда
            await self.api.answer_press(str(press.get("id") or ""))
        if answer.edit and isinstance(msg.get("message_id"), int):
            with contextlib.suppress(TelegramError):
                await self.api.edit_message(chat_id, msg["message_id"], answer, answer.markup)
            return
        await self.api.send_message(chat_id, answer, answer.markup)

    async def run(self, stop: asyncio.Event) -> None:
        with contextlib.suppress(Exception):
            self.username = (await self.api.get_me()).get("username")
        while not stop.is_set():
            try:
                await self.poll_once()
                if self.handler.stand is not None:
                    self.handler.stand.telegram_ok = True
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # сеть, Telegram, помощник — бот не падает, а ждёт и пробует снова
                if self.handler.stand is not None:
                    self.handler.stand.telegram_ok = False  # на табло — «нет связи с Telegram»
                log.warning("telegram: опрос не удался (%s)", type(exc).__name__)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=3)

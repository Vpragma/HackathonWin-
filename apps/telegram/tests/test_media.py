"""Голосовое, кружок и видео в боте: «Пока понимаю только текст.» Помощник не вызывается, файл не скачивается, в
журнал — только вид сообщения; посторонним и в группе бот молчит, как и на текст.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent import texts as tx
from apps.agent.gateway.demo_data import MAIN
from apps.agent.privacy.labeler import user_label
from apps.telegram.bot import MEDIA
from apps.telegram.stand import Stand
from apps.telegram.tests.notify_env import Env
from apps.telegram.tests.test_bot import CHAT, OTHER_CHAT

KINDS = ("voice", "video_note", "video")
ANSWER = "Пока понимаю только текст."


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def send(env: Env, kind: str, chat: int = CHAT, **kw: object) -> list[str]:
    env.tg.media(chat, kind, **kw)
    return env.poll(chat)


def test_kinds_and_text() -> None:
    assert tuple(MEDIA) == KINDS
    assert tx.t("telegram.only_text") == ANSWER


@pytest.mark.parametrize("kind", KINDS)
def test_only_text_is_understood(env: Env, kind: str) -> None:
    env.link()
    assert send(env, kind) == [ANSWER]
    assert env.said == []  # помощника не зовём
    assert env.say("привет") == ["ответ помощника"]  # текст понимаем как раньше


@pytest.mark.security
@pytest.mark.parametrize("kind", KINDS)
def test_file_is_not_downloaded(env: Env, kind: str) -> None:
    env.link()
    env.tg.requests.clear()
    calls = len(env.bank.calls)
    send(env, kind)
    assert env.tg.requests == ["getUpdates", "sendMessage"]  # ни getFile, ни чего-то ещё
    assert len(env.bank.calls) == calls  # и банк не трогаем


@pytest.mark.security
@pytest.mark.parametrize("kind", KINDS)
def test_journal_keeps_only_the_kind(env: Env, kind: str) -> None:
    env.link()
    send(env, kind, caption="Заплати Ковалёву 800 за аренду")
    events = env.journal.by_trace("telegram")
    assert len(events) == 1
    event = events[0]
    assert event.input == {"kind": kind} and event.result_brief == MEDIA[kind]
    assert (event.event, event.actor, event.channel) == ("user_message", "user", "telegram")
    assert event.user == user_label(MAIN)
    text = env.journal_text()
    for secret in ("secret", "секретная", "987654", "audio/ogg", "Ковалёв", "800", str(CHAT), "Тест"):
        assert secret not in text, secret


@pytest.mark.security
@pytest.mark.parametrize("kind", KINDS)
def test_strangers_and_groups_get_nothing(env: Env, kind: str) -> None:
    env.link()
    assert send(env, kind, chat=OTHER_CHAT) == []  # чат не привязан
    assert send(env, kind, from_id=999) == []  # не тот отправитель
    for chat_type in ("group", "supergroup", "channel", ""):
        assert send(env, kind, chat_type=chat_type) == []
    assert env.journal.by_trace("telegram") == []


@pytest.mark.parametrize("caption", ["Заплати Ковалёву 800 за аренду", "не присылай", "/stop", "/start abc"])
def test_caption_is_not_read(env: Env, caption: str) -> None:
    """Подпись под видео — не реплика: помощнику не уходит и настройку не меняет."""
    env.link()
    before = env.kinds()
    assert send(env, "video", caption=caption) == [ANSWER]
    assert env.said == [] and env.kinds() == before


@pytest.mark.security
def test_code_in_caption_is_revoked(env: Env) -> None:
    """Код, присланный подписью под видео, тоже назван не там — гаснет."""
    env.link()
    assert send(env, "video", caption="код 482913") == [tx.t("telegram.code_in_chat")]
    assert ("void_codes", MAIN) in env.bank.calls
    assert env.said == [] and "482913" not in env.journal_text()


@pytest.mark.security
def test_sign_in_caption_signs_nothing(env: Env) -> None:
    env.link()
    assert send(env, "video", caption="подпиши всё") == [ANSWER]
    assert env.said == []


@pytest.mark.parametrize("kind", ["photo", "sticker", "document", "location", "contact"])
def test_other_kinds_are_silent_as_before(env: Env, kind: str) -> None:
    env.link()
    assert send(env, kind) == []
    assert env.journal.by_trace("telegram") == []


def test_voice_wakes_first_messages_after_block(env: Env) -> None:
    """Прислал голосовое — значит, бота не остановил: первым снова пишем."""
    env.link()
    env.money()
    env.tg.refuse = 403
    assert env.tick() == []
    env.tg.refuse = None
    send(env, "voice")
    assert len(env.tick()) == 1


def test_works_when_first_messages_are_off(tmp_path: Path) -> None:
    env = Env(tmp_path, on=False)
    env.link()
    assert send(env, "voice") == [ANSWER]


def test_stand_limits_count_voice_too(env: Env) -> None:
    """У участника стенда голосовое — такое же сообщение: частота и число ограничены."""
    from apps.telegram.links import Binding

    ticks = iter([0.0, 1.0, 100.0, 200.0])
    stand = Stand(None, max_messages=2, clock=lambda: next(ticks))  # type: ignore[arg-type]
    stand.participants[stand.key(CHAT)] = _participant()
    env.bot.handler.stand = stand
    env.links.bind(CHAT, Binding("cl_stand1", "Участник 1", "ИП Участник 1", "t", telegram_user_id=CHAT, stand=True))
    assert send(env, "voice") == [ANSWER]
    assert send(env, "voice") == [tx.t("stand.limit_rate", seconds="3")]
    assert send(env, "video_note") == [ANSWER]
    assert send(env, "voice") == [tx.t("stand.limit_messages", max_messages="2")]
    assert len(env.journal.by_trace("telegram")) == 2  # что отклонил предел, журнал не засоряет


def _participant():  # noqa: ANN202
    from apps.telegram.stand import Participant

    return Participant(n=1, client_id="cl_stand1")

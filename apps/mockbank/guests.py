"""Гости сайта (docs/21, раздел 1.1): вход без пароля, у каждого свой учебный предприниматель.

Гость — копия главного учебного клиента с новыми номерами счетов, как участник стенда, только с правом подписать у себя:
код приходит в окно «телефон». Гости не видят друг друга и готовых клиентов. Пропуск гостя живёт сутки от последнего
действия; кончился — гость и всё, что ему принадлежит, удаляется.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from apps.common.guests import GUEST_PROFILE
from apps.mockbank.core import BankCore, Session
from apps.mockbank.seed import Client
from apps.mockbank.stand import copy_main, remove_clients

STEP = timedelta(minutes=10)  # продлеваем пропуск не на каждом запросе, а раз в десять минут
META_KEY = "guest_last"
OPEN_KEY = "guests_open"


class GuestsFull(Exception):
    """Мест для гостей сейчас нет."""


def is_guest(client: Client) -> bool:
    tail = client.profile.removeprefix(GUEST_PROFILE)
    return tail != client.profile and tail.isdigit()


def ids(core: BankCore) -> set[str]:
    return {c.id for c in core.data.clients if is_guest(c)}


def is_open(core: BankCore, default: bool) -> bool:
    """Открыт ли вход гостям: что нажали в пульте, а пока не нажимали — настройка запуска."""
    value = core.store.meta().get(OPEN_KEY)
    return default if value is None else value == "1"


def set_open(core: BankCore, value: bool) -> int:
    """Открыть или закрыть вход. Закрыли — вошедших выводит сразу: их пропуска и учебные данные удаляются."""
    with core.lock:
        core.store.set_meta(OPEN_KEY, "1" if value else "0")
        return 0 if value else remove_clients(core, ids(core))


def purge(core: BankCore) -> int:
    """Убрать гостей, у которых не осталось действующего пропуска: сутки без действий или выход."""
    with core.lock:
        now = core.now()
        alive = {s.client_id for s in core.rt["sessions"] if not s.revoked and s.expires_at > now}
        return remove_clients(core, ids(core) - alive)


def _place(core: BankCore, limit: int) -> None:
    with core.lock:
        purge(core)
        if len(ids(core)) >= limit:
            raise GuestsFull


def enter(
    core: BankCore, *, limit: int, ttl: timedelta, origin: str | None = None
) -> tuple[Client, dict[str, str], Any]:
    """Новый гость: «Гость N» и его пропуска. Мест нет — `GuestsFull`.
    `origin` — готовый клиент, выбранный на экране «Войти как»: гость получает свою копию его данных под его именем."""
    _place(core, limit)
    # строится доли секунды: замок банка на это время свободен; выбран готовый клиент — с ним, иначе только главный
    source = core.initial(only_main=False) if origin else core.initial()
    with core.lock:
        _place(core, limit)
        n = int(core.store.meta().get(META_KEY, "0")) + 1
        core.store.set_meta(META_KEY, str(n))
        model = next((c for c in source.clients if origin and c.profile == origin), None)
        display = model.display_name if model else f"Гость {n}"
        full = model.full_name if model else f"Индивидуальный предприниматель Гость {n}"
        client = copy_main(
            core, profile=f"{GUEST_PROFILE}{n}", tail=f"_g{n}", display=display, full=full,
            unp_seed=99_500_000 + n % 400_000, iban=8_000_000_000_000_000 + n * 10_000, source=source,
            origin=model.profile if model else "main",
        )  # fmt: skip
        client, tokens, _ = core.login_client(client.id)
        return client, tokens, extend(core, client.id, ttl)


def extend(core: BankCore, client_id: str, ttl: timedelta) -> Any:
    """Пропуска гостя действуют сутки от последнего действия."""
    until = core.now() + ttl
    for s in core.rt["sessions"]:
        if s.client_id == client_id and not s.revoked:
            s.expires_at = until
            core.touch("sessions", s)
    core.flush()
    return until


def seen(core: BankCore, sess: Session, ttl: timedelta) -> None:
    """Гость что-то сделал: продлить его пропуска."""
    with core.lock:
        if sess.expires_at - core.now() < ttl - STEP and is_guest(core.client(sess.client_id)):
            extend(core, sess.client_id, ttl)

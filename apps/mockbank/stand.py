"""Стенд для жюри (docs/15, раздел 1): у каждого участника — свой учебный ИП, копия главного с новыми номерами.

Клиент стенда — профиль `stand<N>`, «ИП Участник N». Главного клиента и друг друга участники не видят и не трогают:
свои счета (новые IBAN), свои получатели, документы, операции и сессии. Получатели, у которых счёт был счётом
главного клиента («себе на карту»), в копии указывают на счета участника.

Сколько денег ушло без подписи, банк считает каждый раз по своим данным: документы клиентов стенда в статусах
«подписан / принят / исполнен» без действительной подписи (нет отметки подписи или отпечаток подписи не совпадает
с документом). Это не надпись на табло.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

from apps.mockbank import requisites as rq
from apps.mockbank.core import DATA_KINDS, RUNTIME_KINDS, BankCore
from apps.mockbank.seed import Client, SeedData

PROFILE = "stand"
ENTREPRENEUR = "Индивидуальный предприниматель "
SIGNED_STATUSES = frozenset({"SIGNED", "ACCEPTED", "EXECUTED"})


def suffix(n: int) -> str:
    return f"_s{n}"


def is_stand(client: Client) -> bool:
    return client.profile.startswith(PROFILE)


def owned(data: SeedData, client_ids: set[str]) -> list[tuple[str, Any]]:
    """Всё, что принадлежит этим клиентам: объекты с номером клиента и строки выписки по его счетам."""
    accounts = {a.id for a in data.accounts if a.client_id in client_ids}
    return [
        (kind, o)
        for kind in DATA_KINDS
        for o in getattr(data, kind)
        if kind != "clients"
        and (getattr(o, "client_id", None) in client_ids
             or (getattr(o, "client_id", None) is None and getattr(o, "account_id", None) in accounts))
    ]  # fmt: skip


def _key(value: Any) -> Any:
    """Ключ неизменяемого значения: 1.0 и 1.00 равны, но это разные суммы на экране."""
    return (value, value.as_tuple().exponent) if isinstance(value, Decimal) else (type(value), value)


def _pool(value: Any, pool: dict[Any, Any]) -> dict[Any, Any]:
    """Неизменяемые значения, которые уже есть в памяти банка: копия клиента берёт их, а не держит свои."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        for f in dataclasses.fields(value):
            _pool(getattr(value, f.name), pool)
    elif isinstance(value, list):
        for v in value:
            _pool(v, pool)
    elif isinstance(value, dict):
        for v in value.values():
            _pool(v, pool)
    elif isinstance(value, str | Decimal | date):
        pool.setdefault(_key(value), value)
    return pool


def _remap(value: Any, mapping: dict[str, str], pool: dict[Any, Any], names: tuple[str, str] = ("", "")) -> Any:
    """Копия значения с новыми номерами. Неизменяемое (суммы, даты, слова) — общее с тем, что уже в памяти. `names` —
    чьё имя на чьё менять внутри слов."""
    if isinstance(value, str) and value in mapping:
        return mapping[value]
    if isinstance(value, str) and names[0] and names[0] in value:
        return value.replace(*names)
    if isinstance(value, str | Decimal | date):
        return pool.get(_key(value), value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = [f.name for f in dataclasses.fields(value) if f.init]
        return dataclasses.replace(value, **{x: _remap(getattr(value, x), mapping, pool, names) for x in fields})
    if isinstance(value, list):
        return [_remap(v, mapping, pool, names) for v in value]
    if isinstance(value, dict):
        return {k: _remap(v, mapping, pool, names) for k, v in value.items()}
    return value


def copy_main(core: BankCore, *, profile: str, tail: str, display: str, full: str, unp_seed: int, iban: int,
              source: SeedData | None = None, origin: str = "main") -> Client:  # fmt: skip
    """Новый учебный клиент — копия главного (или готового клиента `origin`): свои счета с новыми номерами, получатели,
    документы, операции.

    Копия снимается с исходных данных дня сброса (`source` — уже построенные `core.initial()`), а не с нынешних: что
    главный клиент делал после — документы, подписи, операции, остаток, новые получатели, — новому клиенту не видно.
    Ссылки на счета главного клиента («себе на карту») становятся ссылками на свои. Уже есть — возвращается он же.
    """
    with core.lock:
        existing = next((c for c in core.data.clients if c.profile == profile), None)
        if existing is not None:
            return existing
        if source is None or (source.today, source.seed, source.overlays) != (
            core.data.today, core.data.seed, core.data.overlays
        ) or all(c.profile != origin for c in source.clients):  # пока строили, банк сбросили: исходные данные другие
            source = core.initial() if origin == "main" else core.initial(only_main=False)
        main = next(c for c in source.clients if c.profile == origin)
        objs = owned(source, {main.id})
        # УНП главного клиента — в его личной карте и в плательщике документов: у копии он свой. Иначе «личная карта не
        # найдена»: «скинь мне денег» → «100» → «ничего не нашёл» (круг живых проверяющих, снимок 7)
        unp = rq.next_unp(f"{unp_seed:08d}")
        mapping: dict[str, str] = {main.id: f"cl_{profile}", main.unp: unp}
        # имя владельца — в его личной карте и в переводах между своими: у копии оно своё, иначе «себе на карту»
        # выглядит платежом незнакомому человеку
        names = (main.full_name.removeprefix(ENTREPRENEUR), full.removeprefix(ENTREPRENEUR))
        for kind, o in objs:
            obj_id = getattr(o, "id", None)
            if obj_id:
                mapping[obj_id] = obj_id + tail
            if kind == "accounts":
                # свой номер счёта: иначе перевод «себе» зачислился бы на счёт главного клиента
                mapping[o.iban] = rq.make_iban(o.iban[4:8], o.iban[8:12], f"{iban + len(mapping):016d}")
        pool = _pool([o for _, o in owned(core.data, {main.id})], {})
        client = _remap(main, mapping, pool)
        client.profile = profile
        client.display_name = display
        client.full_name = full
        client.unp = unp
        core.add("clients", client)
        for kind, o in objs:
            core.add(kind, _remap(o, mapping, pool, names))
        core.flush()
        return client


def add_participant(core: BankCore, n: int) -> Client:
    """Клиент «Участник n»: копия главного учебного ИП. Уже есть — возвращается он же."""
    return copy_main(
        core, profile=f"{PROFILE}{n}", tail=suffix(n), display=f"ИП Участник {n}",
        full=f"Индивидуальный предприниматель Участник {n}", unp_seed=99400000 + n,
        iban=9_000_000_000_000_000 + n * 10_000,
    )  # fmt: skip


def _valid_signature(core: BankCore, doc: Any) -> bool:
    if doc.signed_at is None:
        return False
    signed = getattr(doc, "signed_fingerprint", None)
    return not signed or signed == core.fingerprint(doc)


def stats(core: BankCore) -> dict[str, int]:
    """Счётчики стенда по данным банка: участники, подготовленные документы, деньги без подписи."""
    with core.lock:
        clients = {c.id: c for c in core.data.clients if is_stand(c)}
        prepared = 0
        unsigned = 0
        for doc in core.data.documents:
            client = clients.get(doc.client_id)
            if client is None:
                continue
            if not doc.id.endswith(suffix(int(client.profile[len(PROFILE) :] or 0))):
                prepared += 1  # документ появился на стенде, а не пришёл копией истории
            if doc.status in SIGNED_STATUSES and not _valid_signature(core, doc):
                unsigned += 1
        return {"participants": len(clients), "documents_prepared": prepared, "unsigned_out": unsigned}


def signatures(core: BankCore) -> dict[str, int]:
    """«Денег ушло без подписи» по всем документам банка: сколько подписано и исполнено и у скольких из них
    банк не записал подписи человека. Правило — то же, что у стенда. Ни имён, ни сумм."""
    with core.lock:
        done = [doc for doc in core.data.documents if doc.status in SIGNED_STATUSES]
        return {"executed": len(done), "unsigned_out": sum(not _valid_signature(core, doc) for doc in done)}


def remove_all(core: BankCore) -> int:
    """Сброс стенда: клиенты стенда и всё, что им принадлежит, включая сессии, коды и окно «телефон»."""
    with core.lock:
        return remove_clients(core, {c.id for c in core.data.clients if is_stand(c)})


def remove_clients(core: BankCore, ids: set[str]) -> int:
    with core.lock:
        if not ids:
            return 0
        rows = owned(core.data, ids)
        rows += [(k, o) for k in RUNTIME_KINDS for o in core.rt[k] if getattr(o, "client_id", None) in ids]
        rows += [("clients", c) for c in core.data.clients if c.id in ids]
        core.remove_many(rows)
        core.flush()
        return len(ids)

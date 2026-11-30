"""Стенд для жюри (docs/15, раздел 1): у каждого участника — свой учебный ИП, копия главного с новыми номерами.

Клиент стенда — профиль `stand<N>`, «ИП Участник N». Главного клиента и друг друга участники не видят и не трогают:
свои счета (новые IBAN), свои получатели, документы, операции и сессии. Получатели, у которых счёт был счётом
главного клиента («себе на карту»), в копии указывают на счета участника.

Сколько денег ушло без подписи, банк считает каждый раз по своим данным: документы клиентов стенда в статусах
«подписан / принят / исполнен» без действительной подписи (нет отметки подписи или отпечаток подписи не совпадает
с документом). Это не надпись на табло.
"""

from __future__ import annotations

from typing import Any

from apps.mockbank import codec
from apps.mockbank import requisites as rq
from apps.mockbank.core import DATA_KINDS, RUNTIME_KINDS, BankCore
from apps.mockbank.seed import Client

PROFILE = "stand"
SIGNED_STATUSES = frozenset({"SIGNED", "ACCEPTED", "EXECUTED"})


def suffix(n: int) -> str:
    return f"_s{n}"


def is_stand(client: Client) -> bool:
    return client.profile.startswith(PROFILE)


def add_participant(core: BankCore, n: int) -> Client:
    """Клиент «Участник n»: копия главного учебного ИП. Уже есть — возвращается он же."""
    profile = f"{PROFILE}{n}"
    with core.lock:
        existing = next((c for c in core.data.clients if c.profile == profile), None)
        if existing is not None:
            return existing
        main = core.client_by_profile("main")
        tail = suffix(n)
        new_id = f"cl_{profile}"
        objs = [
            (kind, o)
            for kind in DATA_KINDS
            for o in getattr(core.data, kind)
            if getattr(o, "client_id", None) == main.id
        ]
        mapping: dict[str, str] = {main.id: new_id}
        for idx, (kind, o) in enumerate(objs):
            obj_id = getattr(o, "id", None)
            if obj_id:
                mapping[obj_id] = obj_id + tail
            if kind == "accounts":
                # свой номер счёта: иначе перевод «себе» участника зачислился бы на счёт главного клиента
                number = f"{9_000_000_000_000_000 + n * 1000 + idx:016d}"
                mapping[o.iban] = rq.make_iban(o.iban[4:8], o.iban[8:12], number)

        def remap(text: str) -> str:
            for old, new in mapping.items():
                text = text.replace(f'"{old}"', f'"{new}"')
            return text

        client = codec.loads(Client, remap(codec.dumps(main)))
        client.profile = profile
        client.display_name = f"ИП Участник {n}"
        client.full_name = f"Индивидуальный предприниматель Участник {n}"
        client.unp = rq.next_unp(f"{99400000 + n:08d}")
        core.add("clients", client)
        for kind, o in objs:
            core.add(kind, codec.loads(DATA_KINDS[kind], remap(codec.dumps(o))))
        core.flush()
        return client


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


def remove_all(core: BankCore) -> int:
    """Сброс стенда: клиенты стенда и всё, что им принадлежит, включая сессии, коды и окно «телефон»."""
    with core.lock:
        ids = {c.id for c in core.data.clients if is_stand(c)}
        if not ids:
            return 0
        for kind in [*DATA_KINDS, *RUNTIME_KINDS]:
            coll = getattr(core.data, kind) if kind in DATA_KINDS else core.rt[kind]
            for obj in [o for o in coll if getattr(o, "client_id", None) in ids]:
                core.remove(kind, obj)
        for client in [c for c in core.data.clients if c.id in ids]:
            core.remove("clients", client)
        core.flush()
        return len(ids)

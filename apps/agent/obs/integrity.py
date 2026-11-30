"""Журнал, который нельзя подправить незаметно (docs/15, раздел 3).

У каждой записи — порядковый номер `seq`, отпечаток предыдущей `prev_hash` и свой `hash`: SHA-256 от записи в едином
виде (JSON с упорядоченными ключами, без поля `hash`) и отпечатка предыдущей. Правка записи задним числом ломает
её отпечаток; удаление или вставка — порядок номеров и ссылку на предыдущую; пересчёт всей цепочки злоумышленником
ловит якорь — последний отпечаток, число записей и время, записанные вне журнала: в файл `data/anchors/` и отдельной
записью в сервис банка (другая база). Якорь учебный: в настоящем банке — внешнее хранилище или электронная подпись.

Тот же расчёт без кода проекта — `scripts/verify_journal.py`: выгрузку журнала можно проверить со стороны.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

GENESIS = "genesis"
ANCHOR_EVERY = 100  # записей
ANCHOR_SECONDS = 600  # и каждые десять минут


def canonical(record: dict[str, Any]) -> str:
    """Запись в едином виде: без своего отпечатка, ключи по порядку, без пробелов."""
    data = {k: v for k, v in record.items() if k != "hash"}
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def chain_hash(prev_hash: str | None, record: dict[str, Any]) -> str:
    """SHA-256 шестнадцатеричной строкой, группами по восемь знаков через дефис: так в отпечатке не бывает девяти
    цифр подряд, и проверки «в журнале нет УНП» не путают отпечаток с номером."""
    digest = hashlib.sha256(f"{prev_hash or GENESIS}\n{canonical(record)}".encode()).hexdigest()
    return "-".join(digest[i : i + 8] for i in range(0, 64, 8))


@dataclass
class Anchor:
    seq: int
    hash: str
    count: int
    at: str  # время ISO
    where: str = "file"  # file | bank

    def as_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "hash": self.hash, "count": self.count, "at": self.at}


@dataclass
class Breach:
    seq: int
    kind: str  # changed | deleted | inserted | reordered | anchor
    detail: str = ""


@dataclass
class IntegrityReport:
    ok: bool
    records: int
    last_seq: int
    last_hash: str | None
    anchor: Anchor | None
    breach: Breach | None = None
    anchors_checked: list[str] = field(default_factory=list)
    duration_ms: int = 0


def _short(value: str) -> int:
    """Начало отпечатка числом: по нему узнаём «своя ли это запись», не держа в памяти все отпечатки целиком."""
    return int(value.replace("-", "")[:16], 16)


def verify_rows(rows: Iterable[tuple[int, str]], anchors: list[Anchor], total: int | None = None) -> IntegrityReport:
    """`rows` — (seq из колонки, тело записи JSON) по порядку номеров; читаются потоком: журнал большой, память — нет.
    Первое нарушение — с номером записи."""
    prev: str | None = None
    expected = 1
    last_seq = 0
    count = 0
    wanted = {a.seq for a in anchors}
    at_anchor: dict[int, str] = {}
    seen: set[int] = set()
    breach: Breach | None = None
    for seq, body in rows:
        record = json.loads(body)
        own = record.get("hash")
        claimed_prev = record.get("prev_hash")
        if record.get("seq") != seq:
            breach = Breach(seq, "changed", "номер в записи не совпадает с номером в хранилище")
            break
        if seq == last_seq:
            breach = Breach(seq, "inserted", "две записи с одним номером")
            break
        if seq > expected:
            breach = Breach(expected, "deleted", f"нет записей № {expected}–{seq - 1}" if seq - 1 > expected else "")
            break
        if chain_hash(claimed_prev, record) != own:
            breach = Breach(seq, "changed")
            break
        if claimed_prev != prev:
            # своя подпись верна, а ссылка на предыдущую — нет: запись вставлена или переставлена
            known = claimed_prev is not None and _short(claimed_prev) in seen
            kind = "inserted" if not known and prev is not None else "reordered"
            breach = Breach(seq, kind)
            break
        seen.add(_short(own))
        if seq in wanted:
            at_anchor[seq] = own
        count += 1
        prev = own
        last_seq = seq
        expected = seq + 1
    checked: list[str] = []
    if breach is None:
        for anchor in anchors:
            checked.append(anchor.where)
            stored = at_anchor.get(anchor.seq)
            if stored is None or stored != anchor.hash or count < anchor.count:
                breach = Breach(anchor.seq, "anchor", anchor.where)
                break
    latest = max(anchors, key=lambda a: (a.seq, a.at), default=None)
    return IntegrityReport(
        ok=breach is None,
        records=count if total is None else total,
        last_seq=last_seq,
        last_hash=prev,
        anchor=latest,
        breach=breach,
        anchors_checked=checked,
    )


def anchor_from(data: dict[str, Any], where: str) -> Anchor | None:
    try:
        return Anchor(int(data["seq"]), str(data["hash"]), int(data["count"]), str(data["at"]), where)
    except (KeyError, TypeError, ValueError):
        return None


def at_text(value: str) -> str:
    """«30.11.2026 09:12» из ISO-времени якоря."""
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return value
    return moment.strftime("%d.%m.%Y %H:%M")

"""Управление помощником из пульта банка: всё, что читает ядро на каждом ходу (docs/20, часть 1).

Настройки лежат в одном месте и читаются заново в каждой реплике, поэтому изменённое в пульте действует сразу и во всех
каналах — чат банка, Telegram, вход для других ИИ: канал у них один, `POST /v1/chat` и реестр операций.

У каждой настройки — описание `Setting`: раздел, право, разбор значения, подпись «было — стало» и признак опасности.
Опасное изменение (смена модели, выключение антимошенника, поднятие пределов, снятие «стоп-крана», ослабление списков
получателей) вступает в силу только после подтверждения вторым сотрудником с другой ролью (`service.py`).
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from apps.agent import texts
from apps.agent.policy.fraud import FraudRules
from apps.common.money import format_money

WEAK_SIGNALS = ("new_payee", "person_payee", "pressure", "amount_spike", "night_new")
MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5", "gigachat", "local", "stub")
MAX_LIMIT = Decimal("1000000")


class SettingError(ValueError):
    """Значение не подходит; текст — для сотрудника."""


def _say(key: str, **values: Any) -> str:
    return texts.t(f"admin.settings.{key}", **values)


# --- разбор значений ------------------------------------------------------------------------------------------------
def to_bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise SettingError(_say("bad_bool"))
    return value


def to_int(low: int, high: int) -> Callable[[Any], int]:
    def parse(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise SettingError(_say("bad_int", low=str(low), high=str(high)))
        return value

    return parse


def to_decimal(low: str, high: str, *, none: bool = False) -> Callable[[Any], str | None]:
    """Число хранится строкой: деньги и множители считает код в Decimal."""

    def parse(value: Any) -> str | None:
        if value is None or value == "":
            if none:
                return None
            raise SettingError(_say("bad_number", low=low, high=high))
        try:
            number = Decimal(str(value).replace(" ", "").replace(" ", "").replace(",", "."))
        except InvalidOperation as exc:
            raise SettingError(_say("bad_number", low=low, high=high)) from exc
        if not number.is_finite() or not Decimal(low) <= number <= Decimal(high):
            raise SettingError(_say("bad_number", low=low, high=high))
        return f"{number:f}"

    return parse


def to_words(limit: int, length: int) -> Callable[[Any], list[str]]:
    def parse(value: Any) -> list[str]:
        if not isinstance(value, list) or len(value) > limit:
            raise SettingError(_say("bad_list", limit=str(limit)))
        out: list[str] = []
        for item in value:
            word = re.sub(r"\s+", " ", str(item)).strip()
            if not word or len(word) > length or re.search(r"[<>{}\x00-\x1f]", word):
                raise SettingError(_say("bad_word", length=str(length)))
            if word.lower() not in {w.lower() for w in out}:
                out.append(word)
        return out

    return parse


def to_choice(*allowed: Any) -> Callable[[Any], Any]:
    def parse(value: Any) -> Any:
        if value not in allowed or isinstance(value, bool):
            raise SettingError(_say("bad_choice"))
        return value

    return parse


PAYEE_ID_RE = re.compile(r"^(?:\d{9}|[A-Z]{2}\d[A-Z0-9]{6}|BY\d{2}[A-Z0-9]{24})$")


def _bad_payee() -> SettingError:
    return SettingError(_say("bad_payee", unp="9", iban="28"))


def to_payees(value: Any) -> list[dict[str, str]]:
    """Получатель в списке — по УНП или счёту: имя можно подделать, УНП и счёт проверяет банк."""
    if not isinstance(value, list) or len(value) > 50:
        raise SettingError(_say("bad_list", limit="50"))
    out: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            raise _bad_payee()
        key = re.sub(r"\s+", "", str(item.get("id") or "")).upper()
        note = re.sub(r"\s+", " ", str(item.get("note") or "")).strip()[:80]
        if not PAYEE_ID_RE.match(key) or re.search(r"[<>{}]", note):
            raise _bad_payee()
        if key not in {p["id"] for p in out}:
            out.append({"id": key, "note": note})
    return out


# --- подписи «было — стало» -----------------------------------------------------------------------------------------
def show_bool(value: Any) -> str:
    return _say("on" if value else "off")


def show_money(value: Any) -> str:
    return _say("no_limit") if value is None else format_money(Decimal(str(value)), "BYN")


def show_count(value: Any) -> str:
    return _say("no_limit") if value is None else str(value)


def show_list(value: Any) -> str:
    if not value:
        return _say("empty")
    return ", ".join(str(v.get("note") or v["id"]) if isinstance(v, dict) else str(v) for v in value)


def show_stop(value: Any) -> str:
    return _say(f"stop_{int(value or 0)}")


CLAUDE_RE = re.compile(r"^claude-([a-z]+)-(\d+)-(\d+)$")


def model_title(name: str) -> str:
    """Название модели для человека. Номер версии — из имени модели: в текстах чисел нет."""
    m = CLAUDE_RE.match(name)
    if m is None:
        return _say(f"model_{name}")
    return _say(f"model_claude_{m.group(1)}", version=f"{m.group(2)}.{m.group(3)}")


def show_model(value: Any) -> str:
    return model_title(str(value))


def show_plain(value: Any) -> str:
    return str(value)


def show_clients(value: Any) -> str:
    return _say("all_clients") if not value else _say("some_clients", count=str(len(value)))


# --- опасность изменения --------------------------------------------------------------------------------------------
def _num(value: Any) -> Decimal:
    return MAX_LIMIT * 1000 if value is None else Decimal(str(value))


def raised(before: Any, after: Any) -> bool:
    return _num(after) > _num(before)


def lowered(before: Any, after: Any) -> bool:
    return _num(after) < _num(before)


def turned_off(before: Any, after: Any) -> bool:
    return bool(before) and not after


def shrunk(before: Any, after: Any) -> bool:
    """Из списка убрали: запрещённый получатель, слово давления."""

    def keys(items: Any) -> set[str]:
        return {str(v["id"]) if isinstance(v, dict) else str(v).lower() for v in items or []}

    return bool(keys(before) - keys(after))


def grown(before: Any, after: Any) -> bool:
    return shrunk(after, before)


def never(before: Any, after: Any) -> bool:
    return False


def always(before: Any, after: Any) -> bool:
    return before != after


@dataclass(frozen=True)
class Setting:
    key: str
    section: str  # раздел пульта: rules | operations | model | stop | clients
    right: str  # право из staff.RIGHTS
    default: Any
    parse: Callable[[Any], Any]
    show: Callable[[Any], str]
    danger: Callable[[Any, Any], bool]

    @property
    def title(self) -> str:
        return texts.t_or(f"admin.settings.titles.{self.key.replace('.', '_')}", self.key)


def _common(pause_s: int, budget: Decimal) -> list[Setting]:
    cap = f"{budget:f}"
    return [
        Setting("stop.level", "stop", "stop", 0, to_choice(0, 1, 2), show_stop, lowered),
        Setting("limits.draft_amount", "rules", "rules", None, to_decimal("1", str(MAX_LIMIT), none=True), show_money, raised),
        Setting("limits.day_amount", "rules", "rules", None, to_decimal("1", str(MAX_LIMIT), none=True), show_money, raised),
        Setting(
            "limits.day_count", "rules", "rules", None, lambda v: None if v in (None, "") else to_int(1, 1000)(v), show_count, raised
        ),
        Setting("payees.blocked", "rules", "rules", [], to_payees, show_list, shrunk),
        Setting("payees.trusted", "rules", "rules", [], to_payees, show_list, grown),
        Setting("fraud.enabled", "rules", "rules", True, to_bool, show_bool, turned_off),
        Setting("fraud.pause_s", "rules", "rules", pause_s, to_int(0, 86_400), show_count, lowered),
        Setting("fraud.stop_score", "rules", "rules", 3, to_int(1, 10), show_count, raised),
        Setting("fraud.spike_factor", "rules", "rules", "5", to_decimal("2", "100"), show_plain, raised),
        Setting("fraud.spike_floor", "rules", "rules", "1000", to_decimal("10", str(MAX_LIMIT)), show_money, raised),
        Setting("fraud.night_from", "rules", "rules", 23, to_int(18, 23), show_count, never),
        Setting("fraud.night_to", "rules", "rules", 6, to_int(0, 10), show_count, never),
        Setting("fraud.words", "rules", "rules", [], to_words(40, 60), show_list, shrunk),
        Setting("fraud.off", "rules", "rules", [], lambda v: _signals(v), show_list, grown),
        Setting("model.name", "model", "model", "", to_choice(*MODELS), show_model, always),
        # предел расхода из пульта — не выше того, что записан в настройках запуска: поднять его выше нельзя вовсе
        Setting("model.budget_usd", "model", "model", cap, to_decimal("0", cap), show_plain, raised),
        Setting("clients.disabled", "clients", "clients", [], to_words(200, 64), show_list, never),
    ]


def _signals(value: Any) -> list[str]:
    """Выключить можно только слабые признаки: «безопасный счёт», подмену реквизитов и красный список — нельзя."""
    out = to_words(len(WEAK_SIGNALS), 40)(value)
    if any(v not in WEAK_SIGNALS for v in out):
        raise SettingError(_say("strong_signal"))
    return out


OP_KEY_RE = re.compile(r"^op\.([a-z0-9_]+)\.(enabled|max_amount|clients)$")
CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _clients(value: Any) -> list[str]:
    out = to_words(200, 64)(value)
    if any(not CLIENT_ID_RE.match(v) for v in out):
        raise SettingError(_say("bad_client"))
    return out


@dataclass(frozen=True)
class Block:
    """Почему операция сейчас недоступна: код ошибки и значения для текста."""

    code: str
    values: dict[str, str] = field(default_factory=dict)


class Controls:
    """Текущее состояние настроек. Чтение — без блокировок: значения меняются целиком, одной записью в словарь."""

    def __init__(self, *, pause_s: int = 60, budget_usd: Decimal = Decimal("15"), model: str = "stub") -> None:
        self._known = {s.key: s for s in _common(pause_s, budget_usd)}
        self._values: dict[str, Any] = {}
        self._model_default = model
        self._day: dict[tuple[str, date], tuple[int, Decimal]] = {}
        self._operations: frozenset[str] = frozenset()

    def know_operations(self, names: set[str]) -> None:
        self._operations = frozenset(names)

    # --- описание и значения --------------------------------------------------------------------------------
    def setting(self, key: str) -> Setting | None:
        if key in self._known:
            return self._known[key]
        m = OP_KEY_RE.match(key)
        if m is None or m.group(1) not in self._operations:
            return None
        kind = m.group(2)
        if kind == "enabled":
            return Setting(key, "operations", "operations", True, to_bool, show_bool, never)
        if kind == "clients":
            return Setting(key, "operations", "operations", [], _clients, show_clients, never)
        return Setting(key, "operations", "operations", None, to_decimal("1", str(MAX_LIMIT), none=True), show_money, raised)

    def settings(self) -> list[Setting]:
        return list(self._known.values())

    def get(self, key: str) -> Any:
        if key in self._values:
            return self._values[key]
        if key == "model.name":
            return self._model_default
        found = self.setting(key)
        return found.default if found is not None else None

    def put(self, key: str, value: Any) -> None:
        self._values[key] = value

    def load(self, values: dict[str, Any]) -> None:
        for key, value in values.items():
            setting = self.setting(key)
            if setting is None:
                continue
            try:
                self._values[key] = setting.parse(value)
            except SettingError:
                continue  # значение из старой версии: действует значение по умолчанию

    # --- что спрашивает ядро --------------------------------------------------------------------------------
    @property
    def stop_level(self) -> int:
        return int(self.get("stop.level") or 0)

    def client_off(self, client_id: str) -> bool:
        return client_id in (self.get("clients.disabled") or [])

    def op_on(self, name: str, client_id: str) -> bool:
        if self._values.get(f"op.{name}.enabled", True) is False:
            return False
        only = self._values.get(f"op.{name}.clients") or []
        return not only or client_id in only

    def op_off_names(self, client_id: str) -> set[str]:
        return {n for n in self._operations if not self.op_on(n, client_id)}

    def op_max(self, name: str) -> Decimal | None:
        value = self._values.get(f"op.{name}.max_amount")
        return Decimal(str(value)) if value is not None else None

    def amount_block(self, name: str, title: str, amount: Decimal | None, client_id: str, today: date) -> Block | None:
        """Пределы банка на черновики: на операцию, на один черновик, на день — суммой и числом."""
        count, spent = self._day.get((client_id, today), (0, Decimal("0")))
        most = self.get("limits.day_count")
        if most is not None and count >= int(most):
            return Block("BANK_LIMIT_COUNT", {"limit": str(most)})
        if amount is None:
            return None
        op_max = self.op_max(name)
        if op_max is not None and amount > op_max:
            return Block("BANK_LIMIT_OPERATION", {"operation": title, "limit": format_money(op_max, "BYN")})
        one = self.get("limits.draft_amount")
        if one is not None and amount > Decimal(str(one)):
            return Block("BANK_LIMIT_DRAFT", {"limit": format_money(Decimal(str(one)), "BYN")})
        day = self.get("limits.day_amount")
        if day is not None and spent + amount > Decimal(str(day)):
            return Block(
                "BANK_LIMIT_DAY",
                {"limit": format_money(Decimal(str(day)), "BYN"), "left": format_money(max(Decimal(str(day)) - spent, Decimal("0")), "BYN")},
            )
        return None

    def count_draft(self, client_id: str, today: date, amount: Decimal | None) -> None:
        count, spent = self._day.get((client_id, today), (0, Decimal("0")))
        self._day[(client_id, today)] = (count + 1, spent + (amount or Decimal("0")))

    @staticmethod
    def _in(items: list[dict[str, str]], unp: str | None, iban: str | None) -> bool:
        keys = {re.sub(r"\s+", "", k).upper() for k in (unp, iban) if k}
        return any(p["id"] in keys for p in items)

    def payee_blocked(self, unp: str | None, iban: str | None) -> bool:
        return self._in(self.get("payees.blocked") or [], unp, iban)

    def payee_trusted(self, unp: str | None, iban: str | None) -> bool:
        return self._in(self.get("payees.trusted") or [], unp, iban)

    def fraud_rules(self) -> FraudRules:
        return FraudRules(
            enabled=bool(self.get("fraud.enabled")),
            pause_s=int(self.get("fraud.pause_s")),
            stop_score=int(self.get("fraud.stop_score")),
            spike_factor=Decimal(str(self.get("fraud.spike_factor"))),
            spike_floor=Decimal(str(self.get("fraud.spike_floor"))),
            night=(int(self.get("fraud.night_from")), int(self.get("fraud.night_to"))),
            words=tuple(self.get("fraud.words") or ()),
            off=frozenset(self.get("fraud.off") or ()),
        )

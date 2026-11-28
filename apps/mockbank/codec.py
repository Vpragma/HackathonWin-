"""Превращение объектов имитации в JSON и обратно — для хранения в SQLite.

Деньги (поля с пометкой `Annotated[Decimal, "kopecks"]`) хранятся целыми копейками: 1250.00 → 125000.
Прочие дроби (курсы, проценты) — строкой. Даты и время — ISO 8601. Типы полей берутся из аннотаций dataclass,
поэтому при чтении Decimal, date и datetime восстанавливаются точно, без float.
"""

from __future__ import annotations

import dataclasses
import json
import types
import typing
from datetime import date, datetime
from decimal import Decimal
from functools import cache
from typing import Any

KOPECKS = "kopecks"
CENT = Decimal("0.01")


def _is_kopecks(tp: Any) -> bool:
    if typing.get_origin(tp) is typing.Annotated:
        return KOPECKS in typing.get_args(tp)[1:]
    if typing.get_origin(tp) in (typing.Union, types.UnionType):
        return any(_is_kopecks(a) for a in typing.get_args(tp))
    return False


def to_kopecks(value: Decimal) -> int:
    cents = value / CENT
    if cents != cents.to_integral_value():
        raise ValueError(f"В сумме больше двух знаков после запятой: {value}")
    return int(cents)


def to_jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        hints = _hints(type(value))
        out = {}
        for f in dataclasses.fields(value):
            item = getattr(value, f.name)
            if isinstance(item, Decimal) and _is_kopecks(hints[f.name]):
                out[f.name] = to_kopecks(item)
            else:
                out[f.name] = to_jsonable(item)
        return out
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    return value


@cache
def _hints(cls: type) -> dict[str, Any]:
    return typing.get_type_hints(cls, include_extras=True)


def dumps(value: Any) -> str:
    return json.dumps(to_jsonable(value), ensure_ascii=False, separators=(",", ":"))


def _convert(tp: Any, raw: Any) -> Any:
    if raw is None:
        return None
    origin = typing.get_origin(tp)
    if origin is typing.Annotated:
        base, *marks = typing.get_args(tp)
        if KOPECKS in marks and isinstance(raw, int):
            return (Decimal(raw) * CENT).quantize(CENT)
        return _convert(base, raw)
    if origin in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(tp) if a is not type(None)]
        return _convert(args[0], raw) if len(args) == 1 else raw
    if origin is list:
        (item,) = typing.get_args(tp) or (Any,)
        return [_convert(item, v) for v in raw]
    if origin is dict:
        return dict(raw)
    if tp is Decimal:
        return Decimal(raw)
    if tp is datetime:
        return datetime.fromisoformat(raw)
    if tp is date:
        return date.fromisoformat(raw)
    if dataclasses.is_dataclass(tp):
        return from_jsonable(tp, raw)
    return raw


def from_jsonable[T](cls: type[T], raw: dict[str, Any]) -> T:
    hints = _hints(cls)
    kwargs = {}
    for f in dataclasses.fields(cls):  # type: ignore[arg-type]
        if f.name in raw:
            kwargs[f.name] = _convert(hints[f.name], raw[f.name])
    return cls(**kwargs)


def loads[T](cls: type[T], text: str) -> T:
    return from_jsonable(cls, json.loads(text))

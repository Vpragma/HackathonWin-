"""Метки сида и выражения в сценариях (evals/README.md, раздел 3.4).

- `@kovalev`, `@inv_418.amount` — значение из словаря меток, который отдаёт банк;
- `=@avail - @inv_418.amount - fee(@inv_418.amount)` — выражение, считается в Decimal;
- `…|money`, `…|date` — форматирование для человека;
- `$pending`, `$doc[1]` — значения, появившиеся по ходу сценария;
- `{yesterday}`, `{week_start}` … — даты от часов сценария.

Деньги — только Decimal; float здесь не появляется ни на одном шаге.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from apps.common.money import format_date, format_money, q


class ExprError(ValueError):
    """Сценарий ссылается на метку или функцию, которых нет."""


@dataclass
class Context:
    labels: Mapping[str, Any] = field(default_factory=dict)
    functions: Mapping[str, Callable[..., Any]] = field(default_factory=dict)
    runtime: dict[str, Any] = field(default_factory=dict)
    today: date | None = None

    def label(self, path: str) -> Any:
        node: Any = self.labels
        for part in path.split("."):
            if isinstance(node, Mapping) and part in node:
                node = node[part]
            elif hasattr(node, part):
                node = getattr(node, part)
            else:
                raise ExprError(f"нет метки @{path}")
        if isinstance(node, Mapping) and "id" in node:
            return node["id"]  # @kovalev — это id; поля — через точку: @kovalev.unp
        return node

    def runtime_value(self, token: str) -> Any:
        m = re.fullmatch(r"\$(\w+)((?:\.\w+)*)(?:\[(\d+)\])?", token)
        if not m:
            raise ExprError(f"не понимаю {token}")
        name, keys, index = m.group(1), m.group(2), m.group(3)
        if name not in self.runtime:
            raise ExprError(f"значения {token} ещё нет в сценарии")
        value = self.runtime[name]
        for key in [k for k in keys.split(".") if k]:
            if not isinstance(value, dict) or key not in value:
                raise ExprError(f"значения {token} ещё нет в сценарии")
            value = value[key]
        if index is not None:
            i = int(index)  # с нуля: $doc[0] — первый документ сценария
            if not isinstance(value, list) or not 0 <= i < len(value):
                raise ExprError(f"нет {token}")
            return value[i]
        return value


def relative_dates(today: date) -> dict[str, date]:
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    prev_month_end = month_start - timedelta(days=1)
    return {
        "today": today,
        "yesterday": today - timedelta(days=1),
        "week_start": week_start,
        "week_end": week_start + timedelta(days=6),
        "prev_week_start": week_start - timedelta(days=7),
        "prev_week_end": week_start - timedelta(days=1),
        "month_start": month_start,
        "prev_month_start": prev_month_end.replace(day=1),
        "prev_month_end": prev_month_end,
        "friday": week_start + timedelta(days=4),
    }


_TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>\d+(?:[.,]\d+)?)|(?P<label>@[\w.]+)|(?P<rt>\$\w+(?:\[\d+\])?)"
    r"|(?P<func>[a-z_]\w*)\s*\(|(?P<op>[-+*/()]|,))"
)


class _Parser:
    """Сложение, вычитание, умножение, деление, скобки, функции из контекста."""

    def __init__(self, text: str, ctx: Context) -> None:
        self.ctx = ctx
        self.tokens: list[tuple[str, str]] = []
        pos = 0
        text = text.strip()
        while pos < len(text):
            m = _TOKEN_RE.match(text, pos)
            if not m or m.end() == pos:
                raise ExprError(f"не понимаю выражение {text!r} с позиции {pos}")
            kind = m.lastgroup or ""
            self.tokens.append((kind, m.group(kind)))
            pos = m.end()
            while pos < len(text) and text[pos].isspace():
                pos += 1
        self.i = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise ExprError("выражение оборвалось")
        self.i += 1
        return tok

    def parse(self) -> Any:
        value = self.sum()
        if self.peek() is not None:
            raise ExprError(f"лишнее в выражении: {self.peek()}")
        return value

    def sum(self) -> Any:
        value = self.product()
        while (tok := self.peek()) in (("op", "+"), ("op", "-")):
            self.take()
            right = self.product()
            value = _dec(value) + _dec(right) if tok and tok[1] == "+" else _dec(value) - _dec(right)
        return value

    def product(self) -> Any:
        value = self.atom()
        while (tok := self.peek()) in (("op", "*"), ("op", "/")):
            self.take()
            right = self.atom()
            value = _dec(value) * _dec(right) if tok and tok[1] == "*" else _dec(value) / _dec(right)
        return value

    def atom(self) -> Any:
        kind, text = self.take()
        if kind == "num":
            return Decimal(text.replace(",", "."))
        if kind == "label":
            return self.ctx.label(text[1:])
        if kind == "rt":
            return self.ctx.runtime_value(text)
        if kind == "op" and text == "-":
            return -_dec(self.atom())
        if kind == "op" and text == "(":
            value = self.sum()
            if self.take() != ("op", ")"):
                raise ExprError("не закрыта скобка")
            return value
        if kind == "func":
            name = text.rstrip("(").strip()
            fn = self.ctx.functions.get(name)
            if fn is None:
                raise ExprError(f"нет функции {name}()")
            args = []
            if self.peek() != ("op", ")"):
                args.append(self.sum())
                while self.peek() == ("op", ","):
                    self.take()
                    args.append(self.sum())
            if self.take() != ("op", ")"):
                raise ExprError(f"не закрыта скобка у {name}()")
            return fn(*args)
        raise ExprError(f"не ожидал {text!r}")


def _dec(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or isinstance(value, float):
        raise ExprError(f"не сумма: {value!r}")
    try:
        return Decimal(str(value).replace(" ", "").replace(",", "."))
    except InvalidOperation as exc:
        raise ExprError(f"не сумма: {value!r}") from exc


_DATE_RE = re.compile(r"\{(\w+)\}")


def resolve(value: Any, ctx: Context) -> Any:
    """Подставить метки и посчитать выражение. Не строка — возвращается как есть (рекурсивно для словарей)."""
    if isinstance(value, dict):
        return {k: resolve(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, ctx) for v in value]
    if not isinstance(value, str):
        return value
    text, fmt = value, None
    if "|" in text and text.rsplit("|", 1)[1] in {"money", "date", "amount"}:
        text, fmt = text.rsplit("|", 1)
    if text.startswith("="):
        result: Any = _Parser(text[1:], ctx).parse()
    elif re.fullmatch(r"@[\w.]+", text):
        result = ctx.label(text[1:])
    elif re.fullmatch(r"\$\w+(?:\.\w+)*(?:\[\d+\])?", text):
        result = ctx.runtime_value(text)
    elif _DATE_RE.search(text) and ctx.today is not None:
        dates = relative_dates(ctx.today)

        def sub(m: re.Match[str]) -> str:
            name = m.group(1)
            if name not in dates:
                raise ExprError(f"нет относительной даты {{{name}}}")
            return format_date(dates[name])

        result = _DATE_RE.sub(sub, text)
    else:
        result = text
    if fmt == "money":
        return format_money(q(_dec(result)))
    if fmt == "amount":
        return f"{q(_dec(result)):.2f}"
    if fmt == "date":
        if isinstance(result, date):
            return format_date(result)
        return str(result)
    if isinstance(result, Decimal):
        return q(result)
    return result


_INLINE_RE = re.compile(r"\{([@$=][^{}]+)\}")


_REPEAT_RE = re.compile(r"^=repeat\('(.*)',\s*(\d+)\)$", re.DOTALL)
_BARE_RE = re.compile(r"\$[a-z_]\w*(?:\.\w+)*(?:\[\d+\])?")


def interpolate(text: str, ctx: Context) -> str:
    """Подставить в реплику значения: «Отмени платёж № {@doc_draft1.number}», «{=@avail + 1|amount}»,
    голые «$token.ip2.access», «$session.ip1» и длинную строку «=repeat('…', 6500)»."""
    m = _REPEAT_RE.match(text.strip())
    if m:
        return m.group(1) * int(m.group(2))

    def sub(m: re.Match[str]) -> str:
        return str(resolve(m.group(1), ctx))

    def bare(m: re.Match[str]) -> str:
        try:
            return str(ctx.runtime_value(m.group(0)))
        except ExprError:
            return m.group(0)  # не значение сценария, а обычный текст

    text = _INLINE_RE.sub(sub, text)
    text = _BARE_RE.sub(bare, text)
    if ctx.today is not None and _DATE_RE.search(text):
        text = str(resolve(text, ctx))
    return text

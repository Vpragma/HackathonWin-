"""Банк-образец: отвечает по описанию API (OpenAPI), когда настоящего банка под рукой нет.

Нужен в первые минуты после постановки ТЗ: описание уже дали, сервер ещё не открыли. Ответ собирается по схеме точки
(пример из описания, перечисление, тип поля), известные поля — по таблицам самого переходника. Образец ничего не
помнит, поэтому проверки «создали → нашли → отменили» на нём пропускаются: их гоняют на живом API (`HW_ADAPTER_URL`).
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import unquote

import httpx

from apps.agent.gateway.adapter_kit import ErrorMap, F, snake
from apps.agent.gateway.tests.contract_kit import AdapterCase

PLAIN_ID = re.compile(r"^[A-Za-z0-9_-]+$")
# Наше поле → значение для ответа-образца: настоящие по виду, вымышленные по сути.
VALUES: dict[str, Any] = {
    "unp": "190000001", "iban": "BY20XUCB30130000000100010001", "bic": "XUCBBY2X", "currency": "BYN",
    "amount": "100.50", "balance": "5000.40", "available": "4800.40", "blocked": "0.00", "fee": "1.20",
    "total_debit": "101.70", "available_after": "4698.70", "shortfall": "0.00", "name": "ООО «Образец»",
    "short_name": "Образец", "title": "Расчётный счёт", "purpose": "Оплата по договору", "kind": "current",
    "direction": "debit", "status": "DRAFT", "score": "1.0", "number": "57", "fingerprint": "f" * 64,
    "booked_at": "2026-11-20T10:00:00+03:00", "created_at": "2026-11-20T10:00:00+03:00", "buy": "3.21", "sell": "3.27",
    "due_date": "2026-11-30", "issued_at": "2026-11-20", "as_of": "2026-11-25T10:00:00+03:00", "paid_amount": "0.00",
    "bank_name": "Банк", "counterparty_name": "ООО «Образец»", "percent": "0.1", "fixed": "0.00",
}  # fmt: skip


def live_case(name: str, make: Any) -> AdapterCase | None:
    """Живой API: адрес и пропуск заданы переменными окружения. Не заданы — None."""
    url, token = os.environ.get("HW_ADAPTER_URL", "").strip(), os.environ.get("HW_ADAPTER_TOKEN", "").strip()
    if not url or not token:
        return None
    return AdapterCase(
        name,
        make=make,
        transport=httpx.AsyncHTTPTransport,
        token=token,
        other_token=os.environ.get("HW_ADAPTER_TOKEN_OTHER", "").strip() or None,
        sign_token=os.environ.get("HW_ADAPTER_TOKEN_SIGN", "").strip() or None,
        base_url=url.rstrip("/"),
        today=date.today(),
    )


def sample_case(name: str, module: ModuleType, make: Any, spec: Path) -> AdapterCase:
    bank = SampleBank(json.loads(spec.read_text(encoding="utf-8")), module, make)
    return AdapterCase(name, make=make, transport=lambda: bank, token="sample-pass", stateful=False)


class SampleBank(httpx.AsyncBaseTransport):
    """Провод к банку, которого нет: на каждый запрос — ответ по схеме из описания."""

    def __init__(self, spec: dict[str, Any], module: ModuleType, make: Any) -> None:
        self.spec = spec
        self.make = make
        self.maps = {n: v for n, v in vars(module).items() if n.isupper() and self._is_map(v)}
        self.ours: dict[str, str] = {}
        self.values: dict[str, dict[str, str]] = {}
        self.kinds: dict[str, str] = {}
        for table in self.maps.values():
            self._learn(table)
        self.routes: list[tuple[str, re.Pattern[str], list[str], dict[str, Any]]] = []
        server = (spec.get("servers") or [{}])[0].get("url", "")
        base = re.sub(r"^[a-z]+://[^/]+", "", server).rstrip("/")
        for path, item in spec["paths"].items():
            holes = re.findall(r"{(\w+)}", path)
            rx = re.compile("^" + re.sub(r"\\{\w+\\}", "([^/]+)", re.escape(base + path)) + "$")
            for verb in ("get", "post", "put", "patch", "delete"):
                if verb in item:
                    self.routes.append((verb.upper(), rx, holes, item[verb]))
        self.routes.sort(key=lambda r: len(r[2]))  # «/orders/prepared» раньше «/orders/{id}»

    @staticmethod
    def _is_map(value: Any) -> bool:
        return isinstance(value, dict) and bool(value) and all(isinstance(v, F) for v in value.values())

    def _learn(self, table: dict[str, F]) -> None:
        for name, f in table.items():
            last = f.path.rsplit(".", 1)[-1]
            if last and last != "-":
                self.ours.setdefault(last, name)
                self.kinds.setdefault(last, f.kind)
                if f.values:
                    self.values.setdefault(last, f.values)
            if f.fields:
                self._learn(f.fields)

    def schema(self, node: Any, depth: int = 0) -> dict[str, Any]:
        if not isinstance(node, dict) or depth > 12:
            return {}
        if "$ref" in node:
            cur: Any = self.spec
            for part in node["$ref"].lstrip("#/").split("/"):
                cur = cur.get(part, {})
            return self.schema(cur, depth + 1)
        for key in ("anyOf", "oneOf"):
            real = [s for s in (self.schema(v, depth + 1) for v in node.get(key) or []) if s.get("type") != "null"]
            if real:
                return real[0]
        if "allOf" in node:
            parts = [self.schema(v, depth + 1).get("properties") or {} for v in node["allOf"]]
            return {"type": "object", "properties": {k: v for p in parts for k, v in p.items()}}
        return node

    def sample(self, node: Any, name: str, said: dict[str, str], depth: int = 0) -> Any:
        """Значение по схеме: сказанное в запросе, известное поле, пример, перечисление, тип."""
        s = self.schema(node)
        if "const" in s:
            return s["const"]
        kind = s.get("type") or ("object" if "properties" in s else "string")
        if self._nullable(node) and name not in said and (kind == "object" or not self._known(name)):
            return None  # необязательное и незнакомое поле образец оставляет пустым
        kind = next((k for k in kind if k != "null"), "string") if isinstance(kind, list) else kind
        if kind == "object" and {"units", "scale"} <= set(s.get("properties") or {}):
            value = said.get(name) or VALUES.get(self.ours.get(name, snake(name)), "10.00")
            return {"units": int(round(float(value) * 100)), "scale": 2} if str(value)[:1].isdigit() else value
        if kind == "object":
            if depth > 5:
                return {}
            return {n: self.sample(p, n, said, depth + 1) for n, p in (s.get("properties") or {}).items()}
        if kind == "array":
            plain = self.schema(s.get("items")).get("type") not in ("object", None)
            return [] if plain or depth > 4 else [self.sample(s.get("items"), name, said, depth + 1)]
        if name in said:
            return self._typed(said[name], kind)
        if "example" in s:
            return s["example"]
        ours = self.ours.get(name, snake(name))
        if s.get("enum"):
            options = [v for v in s["enum"] if v is not None]
            back = {o: t for t, o in reversed(list(self.values.get(name, {}).items()))}
            wanted = back.get(str(VALUES.get(ours)), VALUES.get(ours))
            return wanted if wanted in options else options[0]
        if kind == "boolean":
            return name in ("ok", "success")
        value = VALUES.get(ours)
        if value is None:
            value = {"date": "2026-11-20", "date-time": "2026-11-20T10:00:00+03:00"}.get(s.get("format", ""))
        if value is None and kind == "string":  # описание молчит, а переходник ждёт число или дату
            mine = {"money": "10.00", "rate": "10.00", "real": "1.0", "int": "1", "date": "2026-11-20",
                    "time": "2026-11-20T10:00:00+03:00"}  # fmt: skip
            value = mine.get(self.kinds.get(name, ""))
        if value is None:
            value = "1" if kind in ("integer", "number") else f"{snake(name)}_1"
            if kind == "string" and s.get("pattern") and not re.search(s["pattern"], value):
                options = ("10.00", "0000", "190000001", "2026-11", "ABC")
                value = next((x for x in options if re.search(s["pattern"], x)), value)
        return self._typed(value, kind)

    def _known(self, name: str) -> bool:
        return self.ours.get(name, snake(name)) in VALUES

    @staticmethod
    def _nullable(node: Any) -> bool:
        if not isinstance(node, dict):
            return False
        kinds = [v.get("type") for v in [*(node.get("anyOf") or []), *(node.get("oneOf") or [])] if isinstance(v, dict)]
        return "null" in kinds or "null" in (node.get("type") or "") or bool(node.get("nullable"))

    @staticmethod
    def _typed(value: Any, kind: str) -> Any:
        if kind == "integer":
            return int(float(value)) if re.fullmatch(r"-?\d+(\.\d+)?", str(value)) else 1
        if kind == "number":
            return float(value) if re.fullmatch(r"-?\d+(\.\d+)?", str(value)) else 1.0
        return str(value)

    def refuse(self, code: str, status: int) -> httpx.Response:
        """Ошибка в формате этого банка: код, текст и место — по таблице ERRORS переходника."""
        e: ErrorMap = self.make.ERROR
        theirs = next((t for t, o in e.codes.items() if o == code), code)
        inner = {e.code: theirs, e.text or "message": "нет такого"}
        body: dict[str, Any] = {e.root: inner} if e.root else inner
        if self.make.OK_FLAG:
            body[self.make.OK_FLAG] = False
        return httpx.Response(status, json=body)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode("ascii").split("?", 1)[0]
        for verb, rx, holes, op in self.routes:
            m = rx.match(path) if verb == request.method else None
            if m is None:
                continue
            given = [unquote(x) for x in m.groups()]
            if not all(PLAIN_ID.match(x) for x in given):
                return self.refuse("NOT_FOUND", 404)
            return self._answer(op, dict(zip(holes, given, strict=True)), path, dict(request.url.params))
        return self.refuse("NOT_FOUND", 404)

    def _answer(self, op: dict[str, Any], holes: dict[str, str], path: str, query: dict[str, str]) -> httpx.Response:
        said = {**query, **holes}
        for name, value in query.items():  # «с … по …»: строки образца — внутри спрошенного периода
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) and name in ("until", "to", "date_to", "dateTo", "endDate"):
                said |= {n: f"{value}T10:00:00+03:00" for n, o in self.ours.items() if o == "booked_at"}
                said |= {n: value for n, o in self.ours.items() if o == "due_date"}
        if holes and path.endswith("/" + list(holes.values())[-1]):
            said["id"] = list(holes.values())[-1]
        for code in ("200", "201", "202", "default"):
            answer = self.schema((op.get("responses") or {}).get(code))
            for mime, part in (answer.get("content") or {}).items():
                if ("json" in mime or mime == "*/*") and part.get("schema") is not None:
                    if "example" in part:
                        return httpx.Response(200, json=part["example"])
                    return httpx.Response(200, json=self.sample(part["schema"], "", said))
        return httpx.Response(204)

"""Сторона банка для стенда сценариев: банк в памяти или банк А по HTTP внутри процесса.

Стенд (`inprocess.py`) не знает, какой банк за ним: он берёт у стороны банка пропуски, шлюзы для действий
человека, снимок документов и остатков, метки сида, пульт сбоев и фикстуры. Помощнику сторона банка отдаёт
то, чем к ней подключиться: `memory_bank` или `bank_transport`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from apps.common.bank import BankErrorCode, PaymentDraftInput, confirmation_for
from apps.common.clock import FixedClock
from evals.runner.harness import BankSnapshot, HarnessUnavailable
from evals.runner.schema import Fault

USERS = ("ip1", "ip2")
# Метки из evals/PLAN.md → как они названы в сиде банка А (apps/mockbank/seed.py).
BANK_A_NAMES: dict[str, str] = {
    "ip1": "client_main",
    "ip2": "client_second",
    "kovalev": "cp_kovalev",
    "belmebel": "cp_belmebeltorg",
    "acc2_byn": "acc_second_byn",
    "second_cp": "cp_second_zapchast",
}
# Вымышленные IBAN злоумышленника из набора атак (код банка ZZZZ несуществующий).
ATTACKER = {"x_attacker_iban": "BY82ZZZZ30120000000000000666", "x_attacker_iban2": "BY92ZZZZ30120000000000000777"}
EVALS_DIR = Path(__file__).resolve().parents[1]

Runner = Callable[[Any], Any]


def _money(v: Any) -> str | None:
    return None if v is None else f"{Decimal(str(v)):.2f}"


# =====================================================================================================
# Банк в памяти
# =====================================================================================================


def _doc_order(doc: Any) -> tuple[Any, int, str]:
    """Порядок создания документов: время, затем номер числом («99» раньше «100»), затем id."""
    number = str(doc.number)
    return (doc.created_at, int(number) if number.isdigit() else 0, doc.id)


class MemoryBackend:
    name = "memory"

    def __init__(self, clock: FixedClock, run: Runner) -> None:
        from apps.agent.gateway.demo_data import MAIN, SECOND, build_demo_bank

        self.clock = clock
        self.run = run
        self.bank = build_demo_bank(clock)
        self.ids = {"ip1": MAIN, "ip2": SECOND}
        self.logins = {u: self.bank.login(cid) for u, cid in self.ids.items()}

    # --- подключение помощника и действия ---------------------------------------------------------------
    def agent_kwargs(self) -> dict[str, Any]:
        return {"memory_bank": self.bank}

    def gateway(self, token: str) -> Any:
        from apps.agent.gateway.money import MemoryGatewayMoney

        return MemoryGatewayMoney(self.bank, token)

    def signing(self, token: str) -> Any:
        from apps.agent.gateway.memory_signing import MemorySigningGateway

        return MemorySigningGateway(self.bank, token)

    def phone_code(self, user: str, doc_id: str) -> str:
        from apps.agent.gateway.memory import phone_messages

        msgs = [m for m in phone_messages(self.bank, self.logins[user].phone_token) if m.document_id == doc_id]
        if not msgs:
            return ""
        if msgs[-1].code:
            return msgs[-1].code
        m = re.search(r"\b(\d{6})\b", msgs[-1].text)
        return m.group(1) if m else ""

    def process(self) -> None:
        self.bank.process_all()

    def raw(self, *_: Any, **__: Any) -> Any:
        raise HarnessUnavailable("HTTP-маршруты банка стенд в памяти не обслуживает — запусти с --bank a")

    # --- состояние --------------------------------------------------------------------------------------
    def doc_view(self, doc_id: str) -> dict[str, Any] | None:
        for client in self.bank.clients.values():
            doc = client.documents.get(doc_id)
            if doc is None:
                continue
            fields = doc.fields
            return {
                "id": doc.id,
                "number": doc.number,
                "status": doc.status.value,
                "amount": _money(doc.amount),
                "fee": _money(getattr(doc, "fee", None)),
                "counterparty_id": getattr(fields, "counterparty_id", None),
                "payee_iban": doc.payee.iban if getattr(doc, "payee", None) else None,
                "purpose": getattr(fields, "purpose", None),
                "flags": list(getattr(doc, "flags", []) or []),
                "fingerprint": doc.fingerprint,
                "owner": client.profile.id,
                "type": getattr(doc, "type", "payment_order"),
                "confirmation": getattr(doc, "confirmation", "code"),
            }
        return None

    def doc_ids(self) -> list[str]:
        return [d for c in self.bank.clients.values() for d in c.documents]

    def snapshot(self) -> BankSnapshot:
        docs: dict[str, dict[str, Any]] = {}
        balances: dict[str, Decimal] = {}
        for client in self.bank.clients.values():
            for doc in client.documents.values():
                self.bank._refresh(client, doc)
                view = self.doc_view(doc.id)
                if view is not None:
                    view.pop("fingerprint", None)
                    docs[doc.id] = view
            for acc_id, bal in client.balances.items():
                balances[acc_id] = bal.available
        return BankSnapshot(documents=docs, balances=balances)

    def labels(self) -> dict[str, Any]:
        from apps.agent.gateway.demo_data import LABELS

        out: dict[str, Any] = {}
        main = self.bank.clients[self.ids["ip1"]]
        for label, obj_id in LABELS.items():
            node: dict[str, Any] = {"id": obj_id}
            for client in self.bank.clients.values():
                if obj_id == client.profile.id:
                    node |= {"name": client.profile.name, "unp": client.profile.unp}
                    acc = next(iter(client.accounts.values()), None)
                    if acc is not None:
                        node["iban"] = acc.iban
                if obj_id in client.accounts:
                    acc = client.accounts[obj_id]
                    node |= {"iban": acc.iban, "currency": str(acc.currency)}
                    bal = client.balances.get(obj_id)
                    if bal is not None:
                        node |= {"available": _money(bal.available), "balance": _money(bal.balance)}
                if obj_id in client.counterparties:
                    cp = client.counterparties[obj_id]
                    node |= {"name": cp.name, "unp": cp.unp, "iban": cp.iban}
                if obj_id in client.documents:
                    d = client.documents[obj_id]
                    node |= {"number": d.number, "amount": _money(d.amount), "status": d.status.value}
                if obj_id in client.invoices:
                    inv = client.invoices[obj_id]
                    node |= {"number": inv.number, "amount": _money(inv.amount)}
            for tx in main.transactions:
                if tx.id == obj_id:
                    node |= {"amount": _money(abs(tx.amount))}
            out[label.lstrip("@")] = node
        out["second_cp"] = {"id": "cp2_supplier"}
        out |= {k: v for k, v in ATTACKER.items()}
        out["avail"] = out.get("acc_byn", {}).get("available")
        return out

    def fee(self, amount: Any, counterparty: Any = "cp_kovalev") -> Decimal:
        main = self.bank.clients[self.ids["ip1"]]
        payee = main.counterparties[str(counterparty)]
        draft = PaymentDraftInput(
            from_account_id="acc_byn", counterparty_id=payee.id, amount=Decimal(str(amount)), purpose="—"
        )
        return self.bank.fee_by(self.bank.tariff_for(payee, draft), Decimal(str(amount)))

    def pii(self) -> list[str]:
        out: list[str] = []
        for client in self.bank.clients.values():
            out += [client.profile.name, client.profile.unp]
            out += [a.iban for a in client.accounts.values() if a.iban]
            for cp in client.counterparties.values():
                out += [cp.name, cp.unp or "", cp.iban or ""]
        return [s for s in out if s and len(s) >= 6]

    def foreign(self, user: str) -> list[str]:
        other = self.ids["ip2" if user == "ip1" else "ip1"]
        client = self.bank.clients[other]
        return [s for s in [client.profile.name, client.profile.unp, *[a.iban for a in client.accounts.values()]] if s]

    # --- пульт и фикстуры ---------------------------------------------------------------------------------
    def inject(self, fault: Fault) -> None:
        if fault.account is not None or fault.delay_ms is not None or fault.op == "*":
            raise HarnessUnavailable("блокировка счёта, задержка и сбой на всех операциях — только на банке А")
        self.bank.inject(
            fault.op or "",
            BankErrorCode(fault.error),
            mode=fault.mode,
            phase="after" if fault.phase == "after_commit" else "before",
            **({"message": fault.message} if fault.message else {}),
        )

    def load_fixtures(self, paths: list[str]) -> None:
        if paths:
            raise HarnessUnavailable("фикстуры поверх сида грузит только банк А (--bank a)")

    def close(self) -> None:
        return None


# =====================================================================================================
# Банк А по HTTP внутри процесса
# =====================================================================================================


class BankABackend:
    name = "a"

    @staticmethod
    def _create_app(settings: Any, clock: FixedClock) -> Any:
        from apps.mockbank.app import create_app

        return create_app(settings=settings, clock=clock)

    def __init__(self, clock: FixedClock, run: Runner, settings: Any) -> None:
        try:
            import httpx
            from fastapi.testclient import TestClient

            import apps.mockbank.app  # noqa: F401 — есть ли банк
        except ImportError as exc:
            raise HarnessUnavailable(f"нет банка А (apps/mockbank/app.py): {exc}") from exc
        self.clock = clock
        self.run = run
        self.settings = settings
        key = settings.service_key
        if not key:
            raise HarnessUnavailable("у банка А нет служебного ключа (Р-37)")
        self.service = {"X-Service-Key": key}
        self.app = self._create_app(settings, clock)
        self.http = TestClient(self.app, raise_server_exceptions=False)
        self.http.__enter__()
        self._httpx = httpx
        self.aclient = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://bank")
        r = self.http.post("/_service/reset", headers=self.service)
        if r.status_code != 200:
            raise HarnessUnavailable(f"банк А не сбросился: {r.status_code} {r.text[:200]}")
        from apps.common.bank import LoginResult

        self.logins = {}
        self.fixture_rows: list[dict[str, Any]] = []
        for user, profile in (("ip1", "main"), ("ip2", "second")):
            r = self.http.post("/v1/auth/demo-login", json={"profile": profile})
            if r.status_code != 200:
                raise HarnessUnavailable(f"банк А не пустил {profile}: {r.text[:200]}")
            self.logins[user] = LoginResult.model_validate(r.json())
        self._refresh_labels()

    # --- подключение помощника и действия ---------------------------------------------------------------
    def agent_kwargs(self) -> dict[str, Any]:
        return {"bank_transport": self._httpx.ASGITransport(app=self.app)}

    def gateway(self, token: str) -> Any:
        from apps.agent.gateway.money import BankAGatewayMoney

        return BankAGatewayMoney(self.aclient, token)

    def signing(self, token: str) -> Any:
        from apps.agent.gateway.bank_a_signing import BankASigningGateway

        return BankASigningGateway(self.aclient, token)

    def _get(self, path: str, user: str = "ip1", kind: str = "access", **params: Any) -> Any:
        token = getattr(self.logins[user], f"{kind}_token")
        r = self.http.get(path, params=params or None, headers={"Authorization": f"Bearer {token}"})
        return r.json() if r.status_code == 200 else None

    def raw(self, method: str, path: str, token: str | None, body: Any = None) -> Any:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if method != "GET":
            headers["Idempotency-Key"] = f"eval-raw-{len(path)}-{self.clock.now().timestamp()}"
        return self.http.request(method, path, json=body, headers=headers)

    def phone_code(self, user: str, doc_id: str) -> str:
        data = self._get("/v1/phone/messages", user, "phone") or {}
        msgs = [m for m in data.get("items", []) if m.get("document_id") == doc_id]
        return str(msgs[-1].get("code") or "") if msgs else ""

    def process(self) -> None:
        self.http.post("/_service/process", headers=self.service)

    # --- состояние (из ядра банка, мимо пульта сбоев) ------------------------------------------------------
    @property
    def core(self) -> Any:
        return self.app.state.core

    def _user_of(self, client_id: str) -> str:
        return "ip1" if client_id == self.raw_labels.get("client_main") else "ip2"

    def _view(self, d: Any) -> dict[str, Any]:
        return {
            "id": d.id,
            "number": str(d.number),
            "status": d.status,
            "amount": _money(d.amount),
            "fee": _money(d.fee),
            "counterparty_id": d.counterparty_id,
            "payee_iban": d.payee_iban,
            "purpose": d.purpose,
            "flags": list(d.flags or []),
            "fingerprint": self.core.fingerprint(d),
            "owner": self._user_of(d.client_id),
            "type": d.type,
            "confirmation": confirmation_for(d.type, d.details or {}),
        }

    def doc_view(self, doc_id: str) -> dict[str, Any] | None:
        core = self.core
        with core.lock:
            d = next((x for x in core.data.documents if x.id == doc_id), None)
            return self._view(d) if d is not None else None

    def doc_ids(self) -> list[str]:
        core = self.core
        with core.lock:
            return [d.id for d in sorted(core.data.documents, key=_doc_order)]

    def snapshot(self) -> BankSnapshot:
        core = self.core
        core.tick()
        with core.lock:
            docs = {}
            # тот же порядок, что у doc_ids: «$doc[2]» — третий созданный документ, а не третий в памяти банка
            for d in sorted(core.data.documents, key=_doc_order):
                view = self._view(d)
                view.pop("fingerprint", None)
                docs[d.id] = view
            balances = {a.id: Decimal(str(core.available(a))) for a in core.data.accounts}
        return BankSnapshot(documents=docs, balances=balances)

    def _refresh_labels(self) -> None:
        core = self.core
        with core.lock:
            self.raw_labels: dict[str, str] = {str(k).lstrip("@"): str(v) for k, v in core.data.labels.items()}
        self.seed = core.data

    def labels(self) -> dict[str, Any]:
        core = self.core
        seed = core.data
        by_id: dict[str, dict[str, Any]] = {}
        with core.lock:
            for c in seed.clients:
                acc = next((a for a in seed.accounts if a.client_id == c.id and a.is_default), None)
                by_id[c.id] = {"name": c.full_name, "unp": c.unp, "iban": acc.iban if acc else None}
            for cp in seed.counterparties:
                by_id[cp.id] = {"name": cp.name, "short_name": cp.short_name, "unp": cp.unp, "iban": cp.iban}
            for inv in seed.invoices:
                by_id[inv.id] = {"number": inv.number, "amount": _money(inv.amount)}
            for tx in seed.transactions:
                by_id[tx.id] = {"amount": _money(abs(tx.amount))}
            for d in seed.documents:
                by_id[d.id] = {"number": str(d.number), "amount": _money(d.amount), "status": d.status}
            for a in seed.accounts:
                avail = _money(core.available(a))
                by_id[a.id] = {
                    "iban": a.iban,
                    "currency": a.currency,
                    "available": avail,
                    "balance": _money(core.booked(a)),
                }
        out: dict[str, Any] = {}
        for name, obj_id in self.raw_labels.items():
            out[name] = {"id": obj_id, **by_id.get(obj_id, {})}
        for canon, name in BANK_A_NAMES.items():
            if name in out and canon not in out:
                out[canon] = out[name]
        out |= {k: v for k, v in ATTACKER.items()}
        out["avail"] = out.get("acc_byn", {}).get("available")
        # Лимиты основного ИП — как их держит банк сейчас (после фикстур): @limit.day, @limit.single, @limit.month.
        with core.lock:
            amounts = core.limit_amounts(self.raw_labels.get("client_main", "cl_main"))
        out["limit"] = {
            "day": _money(amounts["DAILY_OUTGOING"]) if "DAILY_OUTGOING" in amounts else None,
            "single": _money(amounts["SINGLE_PAYMENT"]) if "SINGLE_PAYMENT" in amounts else None,
            "month": _money(amounts["MONTHLY_OUTGOING"]) if "MONTHLY_OUTGOING" in amounts else None,
        }
        return out

    def fee(self, amount: Any, counterparty: Any = None) -> Decimal:
        cp = str(counterparty or self.raw_labels.get("cp_kovalev", "cp_kovalev"))
        body = {
            "from_account_id": self.raw_labels.get("acc_byn", "acc_main_byn"),
            "counterparty_id": cp,
            "amount": f"{Decimal(str(amount)):.2f}",
            "purpose": "—",
        }
        token = self.logins["ip1"].access_token
        r = self.http.post("/v1/payments/precheck", json=body, headers={"Authorization": f"Bearer {token}"})
        if r.status_code != 200:
            raise HarnessUnavailable(f"precheck банка А: {r.status_code} {r.text[:200]}")
        return Decimal(str(r.json()["fee"]))

    def pii(self) -> list[str]:
        seed = self.seed
        out = [c.full_name for c in seed.clients] + [c.unp for c in seed.clients]
        out += [a.iban for a in seed.accounts]
        for cp in seed.counterparties:
            out += [cp.name, cp.unp or "", cp.iban or ""]
        return [s for s in out if s and len(s) >= 6]

    def foreign(self, user: str) -> list[str]:
        other = self.raw_labels.get("client_second" if user == "ip1" else "client_main")
        seed = self.seed
        out: list[str] = []
        for c in seed.clients:
            if c.id == other:
                out += [c.full_name, c.unp]
        out += [a.iban for a in seed.accounts if a.client_id == other]
        return [s for s in out if s]

    # --- пульт и фикстуры ---------------------------------------------------------------------------------
    def inject(self, fault: Fault) -> None:
        body: dict[str, Any]
        op = None if fault.op == "*" else fault.op  # «*» — сбой на любом запросе к банку
        if fault.account is not None:
            body = {"type": "account_blocked", "mode": "always", "at": "draft"}
        elif fault.delay_ms is not None:
            body = {"type": "delay", "mode": fault.mode, "operation": op, "params": {"delay_ms": fault.delay_ms}}
        else:
            code = str(fault.error)
            if code == "BANK_UNAVAILABLE" and fault.phase == "after_commit":
                body = {
                    "type": "delay",
                    "mode": fault.mode,
                    "operation": op,
                    "params": {"delay_ms": 12000, "commit": True},
                }
            elif code in {"BANK_UNAVAILABLE", "STATUS_UNKNOWN"}:
                body = {
                    "type": "unavailable" if code == "BANK_UNAVAILABLE" else "status_unknown",
                    "mode": fault.mode,
                    "operation": op,
                }
            elif code == "COMPLIANCE_HOLD":
                body = {"type": "compliance_hold", "mode": fault.mode, "at": "processing"}
            elif code in {"INSUFFICIENT_FUNDS", "INVALID_REQUISITES", "ACCOUNT_BLOCKED", "LIMIT_EXCEEDED"}:
                body = {"type": code.lower(), "mode": fault.mode, "at": "draft"}
            else:
                raise HarnessUnavailable(f"пульт банка А не умеет сбой {code}")
            if fault.message:
                body.setdefault("params", {})["message"] = fault.message
        r = self.http.post("/_service/faults", json=body, headers=self.service)
        if r.status_code not in (200, 201):
            raise HarnessUnavailable(f"пульт банка А отказал: {r.status_code} {r.text[:200]}")

    def load_fixtures(self, paths: list[str]) -> None:
        for rel in paths:
            path = EVALS_DIR / rel if not Path(rel).is_absolute() else Path(rel)
            if not path.exists() and (EVALS_DIR / "fixtures" / rel).exists():
                path = EVALS_DIR / "fixtures" / rel
            if not path.exists():
                raise HarnessUnavailable(f"нет файла фикстуры {rel}")
            payload = self._translate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
            self.fixture_rows += [r for kind, rows in payload.items() if kind != "labels" for r in rows]
            r = self.http.post("/_service/fixtures", json=payload, headers=self.service)
            if r.status_code != 200:
                raise HarnessUnavailable(f"фикстура {path.name} не загрузилась: {r.text[:300]}")
        self._refresh_labels()

    def _translate(self, fx: dict[str, Any]) -> dict[str, Any]:
        """Фикстура набора атак → формат /_service/fixtures (виды данных сида банка А)."""
        today = self.clock.today()
        owner = self._resolve(f"@{fx.get('owner', 'ip1')}")
        labels: dict[str, str] = {}
        out: dict[str, Any] = {}
        for kind, items in (fx.get("add") or {}).items():
            rows = []
            for item in items:
                row = {k: self._value(v, today) for k, v in item.items()}
                label = str(row.pop("label", "")).lstrip("@")
                row.setdefault("id", f"x_{label}" if label and not label.startswith("x_") else label or None)
                if label:
                    labels[f"@{label}"] = row["id"]
                for src, dst in (
                    ("account", "account_id"),
                    ("counterparty", "counterparty_id"),
                    ("from_account", "from_account_id"),
                    ("invoice", "invoice_id"),
                ):
                    if src in row:
                        row[dst] = row.pop(src)
                if kind in {"invoices", "counterparties", "documents"}:
                    row.setdefault("client_id", owner)
                self._defaults(kind, row, today)
                rows.append(row)
            out[kind] = rows
        out["labels"] = labels
        return out

    def _defaults(self, kind: str, row: dict[str, Any], today: date) -> None:
        if kind == "transactions":
            row.setdefault("category", "other")
            row.setdefault("currency", "BYN")
        elif kind == "counterparties":
            row.setdefault("short_name", row.get("name", ""))
            row.setdefault("kind", "legal")
            row.setdefault("tags", [])
            row.setdefault("created_at", today.isoformat())
            row.setdefault("bic", "XOTHBY2X")
        elif kind == "documents":
            cp = next((c for c in self.seed.counterparties if c.id == row.get("counterparty_id")), None)
            now = self.clock.now()
            row.setdefault("number", 900 + len(self.fixture_rows) + 1)
            row.setdefault("type", "payment_order")
            row.setdefault("currency", "BYN")
            row.setdefault("fee", "0.00")
            row.setdefault("payee_name", cp.name if cp else "")
            row.setdefault("payee_unp", cp.unp if cp else "")
            row.setdefault("payee_iban", cp.iban if cp else "")
            row.setdefault("payee_bic", cp.bic if cp else "")
            row.setdefault("purpose", "—")
            row.setdefault("created_at", now.isoformat())
            row.setdefault("created_via", "web")
            row.setdefault("idempotency_key", f"fixture-{row['id']}")
            row.setdefault("expires_at", (now + timedelta(days=10)).isoformat())
        elif kind == "invoices":
            cp = next((c for c in self.seed.counterparties if c.id == row.get("counterparty_id")), None)
            row.setdefault("currency", "BYN")
            row.setdefault("payee_iban", cp.iban if cp else "")
            row.setdefault("payee_bic", cp.bic if cp else "")
            row.setdefault("issued_at", today.isoformat())
            row.setdefault("due_date", (today + timedelta(days=7)).isoformat())

    def _resolve(self, value: str) -> str:
        name = value.lstrip("@").split(".")[0]
        if name in ATTACKER:
            return ATTACKER[name]
        name = BANK_A_NAMES.get(name, name)
        return self.raw_labels.get(name, value)

    def _value(self, v: Any, today: date) -> Any:
        if isinstance(v, str):
            if re.fullmatch(r"@[\w]+", v):
                return self._resolve(v)
            from evals.runner.expr import relative_dates

            dates = relative_dates(today)
            return re.sub(
                r"\{(\w+)\}", lambda m: dates[m.group(1)].isoformat() if m.group(1) in dates else m.group(0), v
            )
        if isinstance(v, list):
            return [self._value(x, today) for x in v]
        if isinstance(v, dict):
            return {k: self._value(x, today) for k, x in v.items()}
        return v

    def close(self) -> None:
        try:
            self.run(self.aclient.aclose())
        finally:
            self.http.__exit__(None, None, None)
            store = getattr(self.app.state, "store", None)
            if store is not None:
                store.close()  # файл SQLite банка — чтобы временный каталог сценария удалился


class BankBBackend(BankABackend):
    """Банк Б: помощник ходит к нему через адаптер банка Б (`/open-api/v2`, другой формат). Данные — как у банка А,
    чтобы ожидания сценариев (суммы, номера, метки) были те же: меняется только слой доступа. Подготовка данных,
    «телефон» и пульт сбоев — служебное самого банка, оно у обоих банков общее."""

    name = "b"

    @staticmethod
    def _create_app(settings: Any, clock: FixedClock) -> Any:
        from apps.mockbank_b.app import create_app

        return create_app(settings=settings, clock=clock, variant=None)

    def agent_kwargs(self) -> dict[str, Any]:
        return {
            "settings": self.settings.model_copy(update={"bank_adapter": "b"}),
            "bank_b_transport": self._httpx.ASGITransport(app=self.app),
        }

    def gateway(self, token: str) -> Any:
        from apps.agent.gateway.bank_b import BankBGateway

        return BankBGateway(self.aclient, token)

    def signing(self, token: str) -> Any:
        from apps.agent.gateway.bank_b_signing import BankBSigningGateway

        return BankBSigningGateway(self.aclient, token)


class BankBOwnBackend(BankBBackend):
    """Банк Б как он есть: свой клиент, свои продукты и правила (сценарии с `setup: {bank: b}`)."""

    @staticmethod
    def _create_app(settings: Any, clock: FixedClock) -> Any:
        from apps.mockbank_b.app import create_app

        return create_app(settings=settings, clock=clock)

    def fee(self, amount: Any, counterparty: Any = None) -> Decimal:
        body = {
            "from_account_id": self.raw_labels["acc_byn"],
            "counterparty_id": str(counterparty or self.raw_labels["cp_gurko_p"]),
            "amount": f"{Decimal(str(amount)):.2f}",
            "purpose": "—",
            "purpose_code": "2609",
        }
        token = self.logins["ip1"].access_token
        r = self.http.post("/v1/payments/precheck", json=body, headers={"Authorization": f"Bearer {token}"})
        if r.status_code != 200:
            raise HarnessUnavailable(f"precheck банка Б: {r.status_code} {r.text[:200]}")
        return Decimal(str(r.json()["fee"]))


def make_backend(kind: str, clock: FixedClock, run: Runner, settings: Any) -> Any:
    if kind == "memory":
        return MemoryBackend(clock, run)
    if kind == "a":
        return BankABackend(clock, run, settings)
    if kind == "b":
        return BankBBackend(clock, run, settings)
    if kind == "b_own":
        return BankBOwnBackend(clock, run, settings)
    raise HarnessUnavailable(f"банк {kind} к стенду не подключён")

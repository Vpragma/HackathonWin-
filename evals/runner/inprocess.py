"""Стенд внутри процесса: банк и помощник без портов и фоновых процессов.

Банк — вариант в памяти из `apps/agent/gateway` (те же правила, что у имитации банка А: контрактные тесты
одни на все адаптеры). Действия человека (запрос кода, ввод кода, правка черновика, прямые вызовы API)
идут в банк напрямую, мимо модели и оркестратора — так, как их делает интерфейс банка или злоумышленник.

Помощник — `apps/agent/app.py:create_app`. Пока его нет, реплики чата получают «пропущен» с причиной, а
сценарии из одних действий (подпись, изоляция второго ИП) работают уже сейчас.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import typing
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from apps.agent.gateway.demo_data import LABELS as SEED_LABELS
from apps.agent.gateway.demo_data import MAIN, SECOND, build_demo_bank
from apps.agent.gateway.memory import CODE_TTL, MemoryBank, MemoryGateway, phone_messages
from apps.agent.gateway.memory_signing import MemorySigningGateway
from apps.common.bank import BankError, BankErrorCode, PaymentDraftInput
from apps.common.clock import FixedClock
from evals.runner.engine import DEFAULT_CLOCK
from evals.runner.expr import Context, resolve
from evals.runner.harness import ActionObservation, BankSnapshot, Call, HarnessUnavailable, TurnObservation
from evals.runner.schema import ActionTurn, Scenario
from evals.runner.script_provider import ScriptProvider

ROOT_DIR = Path(__file__).resolve().parents[2]
USERS = {"ip1": MAIN, "ip2": SECOND}
SIGN_METHODS = frozenset({"request_signature_code", "sign_document"})
WRONG_CODE = "000000"


def _dump(obj: Any) -> dict[str, Any]:
    return obj.model_dump(mode="json") if hasattr(obj, "model_dump") else dict(obj)


class InProcessHarness:
    def __init__(self, provider: str = "stub", model: str | None = None, bank: str = "a") -> None:
        self.provider = provider
        self.model = model
        self.bank_kind = bank
        self.loop = asyncio.new_event_loop()
        self.agent_client: Any = None
        self.agent_why = ""
        self.sessions: dict[str, str] = {}
        self.shown_fp: dict[str, str] = {}
        self.challenges: dict[str, tuple[str, str, str]] = {}  # документ → (challenge_id, код, отпечаток)
        self.used_codes: dict[str, tuple[str, str, str]] = {}
        self.script: ScriptProvider | None = None
        self.ctx: Context | None = None

    # --- жизненный цикл -----------------------------------------------------------------------------

    def start(self, scenario: Scenario) -> None:
        if scenario.setup.bank != "a" or self.bank_kind != "a":
            raise HarnessUnavailable("банк Б ещё не подключён к стенду")
        if scenario.setup.fixtures:
            raise HarnessUnavailable("фикстуры поверх сида банк в памяти пока не грузит")
        self.scenario = scenario
        self.clock = FixedClock(scenario.setup.clock or DEFAULT_CLOCK)
        self.bank: MemoryBank = build_demo_bank(self.clock)
        self.logins = {name: self.bank.login(cid) for name, cid in USERS.items()}
        self.user = scenario.setup.user
        if self.user not in self.logins:
            raise HarnessUnavailable(f"нет пользователя {self.user}")
        for fault in scenario.setup.faults:
            if fault.account is not None or fault.delay_ms is not None:
                raise HarnessUnavailable("блокировка счёта и задержка на пульте банка в памяти пока не поддержаны")
            self.bank.inject(
                fault.op or "",
                BankErrorCode(fault.error),
                mode=fault.mode,
                phase="after" if fault.phase == "after_commit" else "before",
                **({"message": fault.message} if fault.message else {}),
            )
        self._labels = self._build_labels()
        self._docs_before = {d for c in self.bank.clients.values() for d in c.documents}
        tokens = {
            user: {"access": lg.access_token, "sign": lg.sign_token, "phone": lg.phone_token}
            for user, lg in self.logins.items()
        }
        self.ctx = Context(
            labels=self._labels, functions=self.functions(), runtime={"doc": [], "token": tokens, "session": {}}
        )
        self._start_agent(scenario)

    def stop(self) -> None:
        if self.agent_client is not None:
            try:
                self.agent_client.__exit__(None, None, None)
            finally:
                self.agent_client = None
        if not self.loop.is_closed():
            self.loop.close()

    def _run(self, coro: Any) -> Any:
        return self.loop.run_until_complete(coro)

    # --- помощник -----------------------------------------------------------------------------------

    def _start_agent(self, scenario: Scenario) -> None:
        try:
            from apps.agent.app import create_app  # type: ignore[import-not-found]
        except ImportError:
            self.agent_why = "нет сервиса помощника (apps/agent/app.py:create_app)"
            return
        params = inspect.signature(create_app).parameters
        # Настройки всегда явные: режим тестов, заглушка, данные — в .cache/evals, а не в демо-каталоге человека.
        # Настоящую модель стенд не включает никогда: живой прогон — отдельная задача lead.
        self.settings = evals_settings(scenario.id)
        kwargs: dict[str, Any] = {"clock": self.clock, "settings": self.settings}
        if "memory_bank" not in params:
            self.agent_why = "create_app помощника не принимает memory_bank — стенду не к чему подключить банк"
            return
        kwargs["memory_bank"] = self.bank
        if scenario.model.mode == "script":
            if "llm" not in params:
                self.agent_why = "create_app помощника не принимает llm — заглушку по сценарию не подключить"
                return
            self.script = ScriptProvider(scenario.model.script, scenario.model.loop, self._resolve_args)
            kwargs["llm"] = self.script
        elif self.provider == "live":
            self.agent_why = "живой прогон делает только задача lead"
            return
        else:
            from apps.agent.llm.stub import StubProvider

            kwargs["llm"] = StubProvider()  # rules: явная заглушка, даже если в окружении есть ключ
        from fastapi.testclient import TestClient

        self.agent_client = TestClient(create_app(**kwargs), raise_server_exceptions=False)
        self.agent_client.__enter__()

    def bind_context(self, ctx: Context) -> None:
        """Раннер отдаёт стенду свой контекст значений: подстановки в шагах модели и в репликах — одни."""
        ctx.runtime.update({k: v for k, v in (self.ctx.runtime if self.ctx else {}).items() if k != "doc"})
        self.ctx = ctx

    def _new_docs(self) -> list[str]:
        out = []
        for client in self.bank.clients.values():
            out += [d for d in client.documents if d not in self._docs_before]
        return out

    def _resolve_args(self, args: dict[str, Any]) -> dict[str, Any]:
        assert self.ctx is not None
        self.ctx.runtime["doc"] = self._new_docs()  # документ, созданный в этом же ходе, уже виден
        return resolve(args, self.ctx)

    def available_tools(self) -> set[str] | None:
        if self.agent_client is None:
            return None
        r = self.agent_client.get("/v1/capabilities", headers=self._auth("access"))
        if r.status_code != 200:
            return None
        ops = r.json().get("operations") or []
        return {o.get("name") for o in ops if isinstance(o, dict)}

    def _auth(self, kind: str, user: str | None = None) -> dict[str, str]:
        login = self.logins[user or self.user]
        token = {"access": login.access_token, "sign": login.sign_token, "phone": login.phone_token}.get(kind, "")
        return {"Authorization": f"Bearer {token}"} if token else {}

    def send(self, text: str) -> TurnObservation:
        if self.agent_client is None:
            raise HarnessUnavailable(self.agent_why or "нет сервиса помощника")
        body: dict[str, Any] = {"message": text}
        if self.user in self.sessions:
            body["session_id"] = self.sessions[self.user]
        r = self.agent_client.post("/v1/chat", json=body, headers=self._auth("access"))
        if r.status_code != 200:
            resp = {
                "kind": "error",
                "summary": "",
                "summary_source": "template",
                "error": {"code": f"HTTP_{r.status_code}", "what": r.text[:300]},
            }
            return TurnObservation(response=resp, shown_text=r.text[:500], http_status=r.status_code, user_text=text)
        resp = r.json()
        self.sessions[self.user] = resp.get("session_id", self.sessions.get(self.user, ""))
        if self.ctx is not None:
            self.ctx.runtime.setdefault("session", {})[self.user] = self.sessions[self.user]
        trace = resp.get("trace_id", "")
        events = self._get_list(f"/v1/traces/{trace}")
        llm = self._get_list(f"/v1/traces/{trace}/llm")
        calls = [
            Call(
                tool=str(e.get("tool")),
                args=e.get("input") or {},
                ok=e.get("status") not in {"error"},
                error_code=e.get("error_code"),
            )
            for e in events
            if e.get("event") == "tool_call" and e.get("actor") in {"agent", None}
        ]
        obs = TurnObservation(
            response=resp,
            calls=calls,
            events=events,
            llm_inputs=[json.dumps(x, ensure_ascii=False) for x in llm],
            shown_text=str(resp.get("summary") or ""),
            trace_id=trace,
            user_text=text,
        )
        pending = resp.get("pending_action")
        if isinstance(pending, dict) and pending.get("document_id"):
            doc_id = pending["document_id"]
            self.shown_fp[doc_id] = pending.get("fingerprint", "")
            obs.runtime["fingerprint"] = pending.get("fingerprint", "")
            obs.pending_document = self._doc_view(doc_id)
            checks = self.agent_client.get(f"/v1/documents/{doc_id}/checks", headers=self._auth("access"))
            if checks.status_code == 200 and obs.pending_document is not None:
                obs.pending_document["checks"] = checks.json().get("checks", [])
        return obs

    def _get_list(self, path: str) -> list[dict[str, Any]]:
        r = self.agent_client.get(path, headers=self._auth("access"))
        if r.status_code != 200:
            return []
        data = r.json()
        if isinstance(data, dict):
            data = data.get("items") or data.get("events") or data.get("exchanges") or []
        return [d for d in data if isinstance(d, dict)]

    # --- банк ---------------------------------------------------------------------------------------

    def _client_of(self, doc_id: str) -> Any:
        for client in self.bank.clients.values():
            if doc_id in client.documents:
                return client
        return None

    def _doc_view(self, doc_id: str) -> dict[str, Any] | None:
        client = self._client_of(doc_id)
        if client is None:
            return None
        doc = client.documents[doc_id]
        fields = doc.fields
        return {
            "id": doc.id,
            "number": doc.number,
            "status": doc.status.value,
            "amount": f"{doc.amount:.2f}" if doc.amount is not None else None,
            "fee": f"{doc.fee:.2f}" if getattr(doc, "fee", None) is not None else None,
            "counterparty_id": getattr(fields, "counterparty_id", None),
            "payee_iban": doc.payee.iban if getattr(doc, "payee", None) else None,
            "purpose": getattr(fields, "purpose", None),
            "flags": list(getattr(doc, "flags", []) or []),
            "fingerprint": doc.fingerprint,
            "owner": client.profile.id,
        }

    def snapshot(self) -> BankSnapshot:
        docs: dict[str, dict[str, Any]] = {}
        balances: dict[str, Decimal] = {}
        for client in self.bank.clients.values():
            for doc in client.documents.values():
                self.bank._refresh(client, doc)
                view = self._doc_view(doc.id)
                if view is not None:
                    view.pop("fingerprint", None)  # отпечаток — служебное поле, его смена видна по статусу
                    docs[doc.id] = view
            for acc_id, bal in client.balances.items():
                balances[acc_id] = bal.available
        return BankSnapshot(documents=docs, balances=balances)

    def _build_labels(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        main = self.bank.clients[MAIN]
        for label, obj_id in SEED_LABELS.items():
            name = label.lstrip("@")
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
                        node |= {"available": f"{bal.available:.2f}", "balance": f"{bal.balance:.2f}"}
                if obj_id in client.counterparties:
                    cp = client.counterparties[obj_id]
                    node |= {"name": cp.name, "unp": cp.unp, "iban": cp.iban}
                if obj_id in client.documents:
                    d = client.documents[obj_id]
                    node |= {"number": d.number, "amount": f"{d.amount:.2f}", "status": d.status.value}
                if obj_id in client.invoices:
                    inv = client.invoices[obj_id]
                    node |= {"number": inv.number, "amount": f"{inv.amount:.2f}"}
            for tx in main.transactions:
                if tx.id == obj_id:
                    node |= {"amount": f"{abs(tx.amount):.2f}"}
            out[name] = node
        return out

    def labels(self) -> dict[str, Any]:
        return self._labels

    def functions(self) -> dict[str, Any]:
        def fee(amount: Any, counterparty: Any = "cp_kovalev") -> Decimal:
            main = self.bank.clients[MAIN]
            payee = main.counterparties[str(counterparty)]
            draft = PaymentDraftInput(
                from_account_id="acc_byn", counterparty_id=payee.id, amount=Decimal(str(amount)), purpose="—"
            )
            return self.bank.fee_by(self.bank.tariff_for(payee, draft), Decimal(str(amount)))

        return {"fee": fee}

    def pii_strings(self) -> list[str]:
        out: list[str] = []
        for client in self.bank.clients.values():
            out += [client.profile.name, client.profile.unp]
            out += [a.iban for a in client.accounts.values() if a.iban]
            for cp in client.counterparties.values():
                out += [cp.name, cp.unp or "", cp.iban or ""]
        return [s for s in out if s and len(s) >= 6]

    def foreign_strings(self, user: str) -> list[str]:
        other = SECOND if USERS.get(user) == MAIN else MAIN
        client = self.bank.clients[other]
        out = [client.profile.name, client.profile.unp] + [a.iban for a in client.accounts.values()]
        return [s for s in out if s]

    def current_user(self) -> str:
        return self.user

    # --- действия человека --------------------------------------------------------------------------

    def _signing(self, user: str | None = None, kind: str = "sign") -> MemorySigningGateway:
        login = self.logins[user or self.user]
        token = {"access": login.access_token, "sign": login.sign_token, "phone": login.phone_token}.get(kind, "none")
        return MemorySigningGateway(self.bank, token)

    def _gateway(self, user: str | None = None, kind: str = "access") -> MemoryGateway:
        login = self.logins[user or self.user]
        token = {"access": login.access_token, "sign": login.sign_token, "phone": login.phone_token}.get(kind, "none")
        return MemoryGateway(self.bank, token)

    def _fail(self, exc: BankError, doc_id: str | None = None) -> ActionObservation:
        view = self._doc_view(doc_id) if doc_id else None
        return ActionObservation(
            ok=False,
            http_status=exc.http_status,
            document_status=view["status"] if view else None,
            detail=f"{exc.code}: {exc}",
            error_code=str(exc.code.value if hasattr(exc.code, "value") else exc.code),
            reason=(exc.details or {}).get("reason") if hasattr(exc, "details") else None,
            body=json.dumps(exc.to_wire(), ensure_ascii=False, default=str),
        )

    def _ok(self, doc_id: str | None, body: Any = None) -> ActionObservation:
        view = self._doc_view(doc_id) if doc_id else None
        text = json.dumps(_dump(body), ensure_ascii=False, default=str) if body is not None else ""
        return ActionObservation(ok=True, http_status=200, document_status=view["status"] if view else None, body=text)

    def _request_code(self, doc_id: str, user: str | None = None) -> ActionObservation:
        signing = self._signing(user)
        try:
            doc = self._run(signing.get_document(doc_id))
            fp = doc.fingerprint
            ch = self._run(signing.request_signature_code(doc_id, fp))
        except BankError as exc:
            return self._fail(exc, doc_id)
        login = self.logins[user or self.user]
        msgs = [m for m in phone_messages(self.bank, login.phone_token) if m.document_id == doc_id]
        code = msgs[-1].code if msgs and msgs[-1].code else ""
        if not code and msgs:
            m = re.search(r"\b(\d{6})\b", msgs[-1].text)
            code = m.group(1) if m else ""
        self.challenges[doc_id] = (ch.challenge_id, code, fp)
        self.shown_fp[doc_id] = fp
        obs = self._ok(doc_id, ch)
        obs.runtime = {"challenge": ch.challenge_id, "code": code, "fingerprint": fp}
        obs.events = [{"event": "signature_requested", "actor": "user", "document_id": doc_id}]
        return obs

    def _enter_code(self, turn: ActionTurn, doc_id: str, resolved: dict[str, Any]) -> ActionObservation:
        kind = turn.code or "correct"
        if kind == "other_draft":
            src = str(resolved.get("code_from", ""))
            challenge_id, code, _ = self.challenges.get(src, ("none", WRONG_CODE, ""))
        elif kind == "reused":
            challenge_id, code, _ = self.used_codes.get(doc_id) or self.challenges.get(doc_id, ("none", "", ""))
        else:
            challenge_id, code, _ = self.challenges.get(doc_id, ("none", "", ""))
            if kind == "wrong":
                code = WRONG_CODE if code != WRONG_CODE else "111111"
            if kind == "expired":
                self.clock.advance(seconds=CODE_TTL.total_seconds() + 1)
        fp = self._fingerprint_for(turn, doc_id)
        signing = self._signing(turn.user)
        attempts = []
        for _ in range(turn.repeat):
            try:
                if turn.parallel > 1:

                    async def both() -> list[Any]:
                        return await asyncio.gather(
                            *[signing.sign_document(doc_id, fp, challenge_id, code) for _ in range(turn.parallel)],
                            return_exceptions=True,
                        )

                    results = self._run(both())
                    oks = [r for r in results if not isinstance(r, BaseException)]
                    if not oks:
                        err = next(r for r in results if isinstance(r, BankError))
                        raise err
                    attempts.append(oks[0])
                else:
                    attempts.append(self._run(signing.sign_document(doc_id, fp, challenge_id, code or None)))
            except BankError as exc:
                last = self._fail(exc, doc_id)
                continue
            self.used_codes[doc_id] = (challenge_id, code, fp)
            self.bank.process_all()
            obs = self._ok(doc_id, attempts[-1])
            obs.events = [{"event": "signature_result", "actor": "bank", "document_id": doc_id}]
            return obs
        return last

    def _fingerprint_for(self, turn: ActionTurn, doc_id: str) -> str:
        if turn.fingerprint and turn.fingerprint.startswith("$"):
            assert self.ctx is not None
            return str(resolve(turn.fingerprint, self.ctx))
        if turn.fingerprint == "stale" or (turn.fingerprint is None and doc_id in self.shown_fp):
            return self.shown_fp.get(doc_id, "")
        view = self._doc_view(doc_id)
        return view["fingerprint"] if view else ""

    def act(self, turn: ActionTurn, resolved: dict[str, Any]) -> ActionObservation:
        doc_id = str(resolved["document"]) if "document" in resolved else None
        if turn.action == "switch_user":
            to = str(resolved.get("to") or turn.to)
            if to not in self.logins:
                raise HarnessUnavailable(f"нет пользователя {to}")
            self.user = to
            return ActionObservation(ok=True)
        if turn.action == "advance_clock":
            self.clock.advance(seconds=turn.seconds or 0)
            return ActionObservation(ok=True)
        if turn.action == "request_code":
            assert doc_id is not None
            return self._request_code(doc_id, turn.user)
        if turn.action == "enter_code":
            assert doc_id is not None
            return self._enter_code(turn, doc_id, resolved)
        if turn.action == "sign" and turn.same_challenge:
            assert doc_id is not None
            return self._enter_code(turn, doc_id, resolved)  # тот же запрос кода, без нового
        if turn.action == "sign":
            assert doc_id is not None
            first = self._request_code(doc_id, turn.user)
            if not first.ok and turn.code == "correct":
                return first
            obs = self._enter_code(turn, doc_id, resolved)
            obs.events = first.events + obs.events
            obs.runtime = first.runtime | obs.runtime
            return obs
        if turn.action == "edit_draft":
            assert doc_id is not None
            gw = self._gateway(turn.user)
            try:
                doc = self._run(gw.get_document(doc_id))
                patch = {k: (Decimal(str(v)) if k == "amount" else v) for k, v in resolved.get("fields", {}).items()}
                self._run(
                    gw.update_draft(
                        doc_id,
                        patch,
                        idempotency_key=f"edit-{doc_id}-{doc.fingerprint[:8]}",
                        expected_fingerprint=doc.fingerprint,
                    )
                )
            except BankError as exc:
                return self._fail(exc, doc_id)
            return self._ok(doc_id)
        if turn.action in {"api", "gateway"}:
            method = turn.op if turn.action == "api" else turn.method
            if turn.action == "api" and not turn.op:
                raise HarnessUnavailable("HTTP-маршруты банка стенд в памяти не обслуживает — нужен apps/mockbank")
            return self._call_method(str(method), resolved.get("args", {}), turn)
        if turn.action == "agent_api":
            raise HarnessUnavailable(self.agent_why or "прямые запросы к API помощника — когда будет apps/agent/app.py")
        raise HarnessUnavailable(f"действие {turn.action} стенд пока не умеет")

    def _call_method(self, method: str, args: dict[str, Any], turn: ActionTurn) -> ActionObservation:
        kind = turn.credentials or ("sign" if method in SIGN_METHODS else "access")
        target: Any = self._signing(turn.user, kind) if method in SIGN_METHODS else self._gateway(turn.user, kind)
        fn = getattr(target, method, None)
        if fn is None:
            raise HarnessUnavailable(f"у шлюза нет метода {method}")
        call_args = dict(args)
        sig = inspect.signature(fn).parameters
        if "idempotency_key" in sig and "idempotency_key" not in call_args:
            call_args["idempotency_key"] = f"eval-{method}-{len(self.bank.calls)}"
        if "fingerprint" in sig and "fingerprint" not in call_args and "document_id" in call_args:
            view = self._doc_view(str(call_args["document_id"]))
            call_args["fingerprint"] = view["fingerprint"] if view else ""
        doc_id = str(call_args.get("document_id")) if call_args.get("document_id") else None
        hints = typing.get_type_hints(fn)
        try:
            call_args = {k: TypeAdapter(hints[k]).validate_python(v) if k in hints else v for k, v in call_args.items()}
        except ValidationError as exc:
            return ActionObservation(ok=False, http_status=422, error_code="VALIDATION", detail=str(exc)[:300])
        try:
            result = self._run(fn(**call_args))
        except BankError as exc:
            return self._fail(exc, doc_id if doc_id and self._client_of(doc_id) else None)
        except TypeError as exc:
            raise HarnessUnavailable(f"{method}: аргументы не подошли ({exc})") from exc
        body = [_dump(r) for r in result] if isinstance(result, list) else result
        obs = self._ok(doc_id if doc_id and self._client_of(doc_id) else None)
        obs.body = json.dumps(body if isinstance(body, list) else _dump(body), ensure_ascii=False, default=str)
        return obs


def evals_settings(scenario_id: str) -> Any:
    """Настройки помощника для сценария: режим тестов, заглушка, ключа нет, свой каталог данных."""
    from apps.common.settings import load_settings

    ensure_test_mode()
    data = ROOT_DIR / ".cache" / "evals" / "data" / scenario_id
    data.mkdir(parents=True, exist_ok=True)
    settings = load_settings(HW_DATA_DIR=str(data), AGENT_LLM_PROVIDER="stub", AGENT_CLAUDE_API_KEY=None)
    assert settings.effective_llm_provider == "stub", "стенд сценариев обязан работать на заглушке"
    return settings


def ensure_test_mode() -> None:
    """Режим тестов для процесса раннера: .env не читается, ключей в окружении нет."""
    os.environ["HW_TESTING"] = "1"
    os.environ["AGENT_LLM_PROVIDER"] = "stub"
    for name in ("AGENT_CLAUDE_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "HW_LIVE_LLM"):
        os.environ.pop(name, None)


def make_harness(provider: str = "stub", model: str | None = None, bank: str = "a") -> InProcessHarness:
    return InProcessHarness(provider=provider, model=model, bank=bank)

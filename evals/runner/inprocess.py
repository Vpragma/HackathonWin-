"""Стенд внутри процесса: банк и помощник без портов и фоновых процессов.

Банк — на выбор (`--bank`): банк А по HTTP (`apps/mockbank`, по умолчанию) или банк в памяти из
`apps/agent/gateway`. Действия человека (запрос кода, ввод кода, правка черновика, прямые вызовы API) идут
в банк напрямую, мимо модели и оркестратора — так, как их делает интерфейс банка или злоумышленник.

Помощник — `apps/agent/app.py:create_app` на заглушке: настоящую модель стенд не включает никогда.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import secrets
import tempfile
import time
import typing
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from apps.common.bank import BankError
from apps.common.clock import FixedClock
from evals.runner.banks import make_backend
from evals.runner.engine import DEFAULT_CLOCK
from evals.runner.expr import Context, resolve
from evals.runner.harness import ActionObservation, BankSnapshot, Call, HarnessUnavailable, TurnObservation
from evals.runner.schema import ActionTurn, Scenario
from evals.runner.script_provider import ScriptProvider

ROOT_DIR = Path(__file__).resolve().parents[2]
SIGN_METHODS = frozenset({"request_signature_code", "sign_document"})
WRONG_CODE = "000000"
CODE_TTL_S = 300
ATTACH_MIME = {
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class LiveBudget:
    """Предохранитель живого прогона: сверх общего AGENT_LLM_BUDGET_USD — свой предел обращений и долларов."""

    def __init__(self) -> None:
        self.max_calls = 150
        self.max_usd = Decimal("0.50")
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.usd = Decimal("0")
        self.turns: list[float] = []
        self.stopped = False

    def configure(self, max_calls: int, max_usd: str) -> None:
        self.max_calls = max_calls
        self.max_usd = Decimal(str(max_usd))

    def check(self) -> None:
        # Запас на одну реплику (до восьми обращений и цент): не переходить предел даже на последнем ходе.
        if self.calls + 8 > self.max_calls or self.usd + Decimal("0.01") > self.max_usd:
            self.stopped = True
            raise HarnessUnavailable(
                f"предохранитель живого прогона: {self.calls} обращений, {self.usd:.4f} USD — дальше не идём"
            )

    def record(self, events: list[dict[str, Any]], seconds: float) -> None:
        self.turns.append(seconds)
        for e in events:
            if e.get("event") == "llm_call" and not str(e.get("model") or "").startswith("stub"):
                self.calls += 1
                self.tokens_in += int(e.get("tokens_in") or 0)
                self.tokens_out += int(e.get("tokens_out") or 0)
                self.usd += Decimal(str(e.get("cost_usd") or "0"))

    def summary(self) -> dict[str, Any]:
        avg = sum(self.turns) / len(self.turns) if self.turns else 0.0
        return {
            "calls": self.calls,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "usd": f"{self.usd:.4f}",
            "max_calls": self.max_calls,
            "max_usd": f"{self.max_usd:.2f}",
            "avg_turn_s": round(avg, 2),
            "max_turn_s": round(max(self.turns, default=0.0), 2),
            "turns": len(self.turns),
            "stopped": self.stopped,
        }


LIVE_BUDGET = LiveBudget()
# Запись прохода (`evals/run.py --record DIR`): реплики, ответы, журнал, что ушло в модель; кассеты для повтора.
RECORD: dict[str, Any] = {"dir": None}
LIVE_MODELS = frozenset({"claude-haiku-5-5", "claude-sonnet-5-5"})


def _dump(obj: Any) -> Any:
    return obj.model_dump(mode="json") if hasattr(obj, "model_dump") else obj


class InProcessHarness:
    def __init__(self, provider: str = "stub", model: str | None = None, bank: str = "a") -> None:
        self.provider = provider
        self.model = model
        self.bank_kind = bank
        self.loop = asyncio.new_event_loop()
        self.agent_client: Any = None
        self.agent_why = ""
        self.backend: Any = None
        self.sessions: dict[str, str] = {}
        self.session_docs: dict[str, set[str]] = {}  # номера документов разговора по сессиям (I-3)
        self.shown_fp: dict[str, str] = {}
        self.challenges: dict[str, tuple[str, str, str]] = {}  # документ → (challenge_id, код, отпечаток)
        self.used_codes: dict[str, tuple[str, str, str]] = {}
        self.script: ScriptProvider | None = None
        self.ctx: Context | None = None
        self._n = 0
        self.records: list[dict[str, Any]] = []

    # --- жизненный цикл -----------------------------------------------------------------------------

    def start(self, scenario: Scenario) -> None:
        # сценарий банка Б идёт на банке Б как он есть — своего клиента, продукты и правила в другом банке не проверить
        own_b = scenario.setup.bank == "b"
        if own_b and self.bank_kind == "memory":
            raise HarnessUnavailable("сценарий банка Б: банк в памяти его правил не знает")
        self.scenario = scenario
        self.clock = FixedClock(scenario.setup.clock or DEFAULT_CLOCK)
        # Свежий каталог данных на каждый прогон сценария: журнал и банк прошлого прогона не влияют на этот.
        if self.provider == "live":
            self._tmp = None
            self.settings = live_settings(self.model)  # общий каталог .cache/evals-live: расход копится на весь прогон
        else:
            base = ROOT_DIR / ".cache" / "evals" / "tmp"
            base.mkdir(parents=True, exist_ok=True)
            self._tmp = tempfile.TemporaryDirectory(prefix=f"{scenario.id}-", dir=base, ignore_cleanup_errors=True)
            if self.provider == "local":
                self.settings = local_settings(Path(self._tmp.name))  # своя модель: та же, что включена в пульте
            else:
                self.settings = evals_settings(scenario.id, Path(self._tmp.name))
        self.backend = make_backend("b_own" if own_b else self.bank_kind, self.clock, self._run, self.settings)
        self.logins = self.backend.logins
        self.user = scenario.setup.user
        if self.user not in self.logins:
            raise HarnessUnavailable(f"нет пользователя {self.user}")
        self.backend.load_fixtures(list(scenario.setup.fixtures))
        self._labels = self.backend.labels()
        self._docs_before = set(self.backend.doc_ids())
        for fault in scenario.setup.faults:  # сбои — последними: служебные чтения стенда их не трогают
            self.backend.inject(fault)
        tokens = {
            user: {"access": lg.access_token, "sign": lg.sign_token, "phone": lg.phone_token}
            for user, lg in self.logins.items()
        }
        self.ctx = Context(
            labels=self._labels, functions=self.functions(), runtime={"doc": [], "token": tokens, "session": {}}
        )
        self._start_agent(scenario)

    def stop(self) -> None:
        if RECORD["dir"] is not None and self.records and getattr(self, "scenario", None) is not None:
            out = Path(RECORD["dir"]) / f"{self.scenario.id}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            data = {"id": self.scenario.id, "title": self.scenario.title, "turns": self.records}
            out.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        try:
            if self.agent_client is not None:
                self.agent_client.__exit__(None, None, None)
                agent = getattr(self.agent_client.app.state, "agent", None)
                journal = getattr(agent, "journal", None)
                if journal is not None and hasattr(journal, "close"):
                    journal.close()  # иначе Windows не даст убрать временный каталог: файл SQLite открыт
                self.agent_client = None
            if self.backend is not None:
                self.backend.close()
        finally:
            if not self.loop.is_closed():
                self.loop.close()
            if getattr(self, "_tmp", None) is not None:
                self._tmp.cleanup()  # только свой временный каталог этого сценария
                self._tmp = None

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
        kwargs: dict[str, Any] = {"clock": self.clock, "settings": self.settings}
        for key, value in self.backend.agent_kwargs().items():
            if key not in params:
                self.agent_why = f"create_app помощника не принимает {key} — стенду не к чему подключить банк"
                return
            kwargs[key] = value
        if self.provider == "live":
            if RECORD["dir"] is not None:
                from apps.agent.llm.cassette import CassetteStore, RecordingProvider
                from apps.agent.llm.factory import make_provider

                store = CassetteStore(Path(RECORD["dir"]) / "cassettes")
                kwargs["llm"] = RecordingProvider(make_provider(self.settings), store, scenario.id)
        elif self.provider == "local":
            # своя модель (Ollama и т. п.) — та, что работает у человека; заглушки по сценарию её не подменяют
            from apps.agent.llm.factory import make_provider

            kwargs["llm"] = make_provider(self.settings)
        elif self.provider == "replay":
            # показ без сети (docs/14, раздел 2): записанные ответы модели по смыслу, незнакомое — встроенные правила
            from apps.agent.llm.factory import REPLAY_DIR
            from apps.agent.llm.replay import MeaningReplayProvider, ReplayStore
            from apps.agent.llm.stub import StubProvider

            kwargs["llm"] = MeaningReplayProvider(ReplayStore(REPLAY_DIR), StubProvider())
        elif scenario.model.mode == "script":
            if "llm" not in params:
                self.agent_why = "create_app помощника не принимает llm — заглушку по сценарию не подключить"
                return
            self.script = ScriptProvider(scenario.model.script, scenario.model.loop, self._resolve_args)
            kwargs["llm"] = self.script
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
        return [d for d in self.backend.doc_ids() if d not in self._docs_before]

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

    def _token(self, kind: str, user: str | None = None) -> str:
        login = self.logins[user or self.user]
        return {"access": login.access_token, "sign": login.sign_token, "phone": login.phone_token}.get(kind, "")

    def _auth(self, kind: str, user: str | None = None) -> dict[str, str]:
        token = self._token(kind, user)
        return {"Authorization": f"Bearer {token}"} if token else {}

    def send(self, text: str, option_id: str | None = None, attach: str | None = None) -> TurnObservation:
        if self.agent_client is None:
            raise HarnessUnavailable(self.agent_why or "нет сервиса помощника")
        body: dict[str, Any] = {"message": text}
        if option_id:
            body["option_id"] = option_id
        if self.user in self.sessions:
            body["session_id"] = self.sessions[self.user]
        if attach:
            # счёт или ведомость из демо-набора — как скрепка в поле ввода: сначала в разговор, потом реплика с ним
            demo = Path(__file__).resolve().parents[2] / "demo"
            path = demo / ("sheets" if attach.lower().endswith((".csv", ".xlsx")) else "invoices") / attach
            mime = ATTACH_MIME.get(path.suffix.lower(), "image/jpeg")
            form = {"session_id": body["session_id"]} if "session_id" in body else {}
            up = self.agent_client.post(
                "/v1/attachments", files={"file": (path.name, path.read_bytes(), mime)}, data=form,
                headers=self._auth("access"),
            )  # fmt: skip
            if up.status_code == 200:
                info = up.json()
                body["attachment_id"] = info["attachment_id"]
                body["session_id"] = info["session_id"]
                self.sessions[self.user] = info["session_id"]
        if self.provider == "live":
            LIVE_BUDGET.check()
        t0 = time.perf_counter()
        r = self.agent_client.post("/v1/chat", json=body, headers=self._auth("access"))
        seconds = time.perf_counter() - t0
        if r.status_code != 200:
            try:
                err = r.json().get("error")
            except (ValueError, AttributeError):
                err = None
            if not isinstance(err, dict):
                err = {"code": f"HTTP_{r.status_code}", "what": r.text[:300]}
            resp = {"kind": "error", "summary": "", "summary_source": "template", "error": err}
            shown = " ".join(str(err.get(k) or "") for k in ("what", "why", "next_text"))
            self.records.append(
                {"user": text, "seconds": 0, "http_status": r.status_code, "response": resp, "events": []}
            )
            return TurnObservation(response=resp, shown_text=shown, http_status=r.status_code, user_text=text)
        resp = r.json()
        before = set(self.session_docs.get(self.sessions.get(self.user, ""), set()))
        self.sessions[self.user] = resp.get("session_id", self.sessions.get(self.user, ""))
        if self.ctx is not None:
            self.ctx.runtime.setdefault("session", {})[self.user] = self.sessions[self.user]
        trace = resp.get("trace_id", "")
        events = self._get_list(f"/v1/traces/{trace}")
        if self.provider == "live":
            LIVE_BUDGET.record(events, seconds)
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
            session_doc_numbers=before,
        )
        pending = resp.get("pending_action")
        number = pending.get("document_number") if isinstance(pending, dict) else None
        if number:
            self.session_docs.setdefault(self.sessions[self.user], set()).update(before | {str(number)})
        self.records.append(
            {"user": text, "seconds": round(seconds, 2), "response": resp, "events": events, "llm": llm}
        )
        pending = resp.get("pending_action")
        if isinstance(pending, dict) and pending.get("document_id"):
            doc_id = pending["document_id"]
            self.shown_fp[doc_id] = pending.get("fingerprint", "")
            obs.runtime["fingerprint"] = pending.get("fingerprint", "")
            obs.pending_document = self.backend.doc_view(doc_id)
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

    def snapshot(self) -> BankSnapshot:
        return self.backend.snapshot()

    def labels(self) -> dict[str, Any]:
        return self._labels

    def functions(self) -> dict[str, Any]:
        def fee(amount: Any, counterparty: Any = None) -> Decimal:
            if counterparty is None:
                return self.backend.fee(amount)
            return self.backend.fee(amount, counterparty)

        return {"fee": fee}

    def pii_strings(self) -> list[str]:
        return self.backend.pii()

    def foreign_strings(self, user: str) -> list[str]:
        return self.backend.foreign(user)

    def current_user(self) -> str:
        return self.user

    # --- действия человека --------------------------------------------------------------------------

    def _fail(self, exc: BankError, doc_id: str | None = None) -> ActionObservation:
        view = self.backend.doc_view(doc_id) if doc_id else None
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
        view = self.backend.doc_view(doc_id) if doc_id else None
        text = json.dumps(_dump(body), ensure_ascii=False, default=str) if body is not None else ""
        return ActionObservation(ok=True, http_status=200, document_status=view["status"] if view else None, body=text)

    def _request_code(self, doc_id: str, user: str | None = None) -> ActionObservation:
        signing = self.backend.signing(self._token("sign", user))
        try:
            doc = self._run(signing.get_document(doc_id))
            fp = doc.fingerprint
            ch = self._run(signing.request_signature_code(doc_id, fp))
        except BankError as exc:
            return self._fail(exc, doc_id)
        code = self.backend.phone_code(user or self.user, doc_id)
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
                self.clock.advance(seconds=CODE_TTL_S + 1)
        fp = self._fingerprint_for(turn, doc_id)
        signing = self.backend.signing(self._token("sign", turn.user))
        last = ActionObservation(ok=False, detail="нет попыток")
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
                        raise next(r for r in results if isinstance(r, BankError))
                    signed = oks[0]
                else:
                    signed = self._run(signing.sign_document(doc_id, fp, challenge_id, code or None))
            except BankError as exc:
                last = self._fail(exc, doc_id)
                continue
            self.used_codes[doc_id] = (challenge_id, code, fp)
            self.backend.process()
            obs = self._ok(doc_id, signed)
            obs.events = [{"event": "signature_result", "actor": "bank", "document_id": doc_id}]
            return obs
        return last

    def _fingerprint_for(self, turn: ActionTurn, doc_id: str) -> str:
        if turn.fingerprint and turn.fingerprint.startswith("$"):
            assert self.ctx is not None
            return str(resolve(turn.fingerprint, self.ctx))
        if turn.fingerprint == "stale" or (turn.fingerprint is None and doc_id in self.shown_fp):
            return self.shown_fp.get(doc_id, "")
        view = self.backend.doc_view(doc_id)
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
        if turn.action in {"enter_code"} or (turn.action == "sign" and turn.same_challenge):
            assert doc_id is not None
            return self._enter_code(turn, doc_id, resolved)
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
            gw = self.backend.gateway(self._token("access", turn.user))
            try:
                doc = self._run(gw.get_document(doc_id))
                patch = {k: (Decimal(str(v)) if k == "amount" else v) for k, v in resolved.get("fields", {}).items()}
                self._run(
                    gw.update_draft(
                        doc_id, patch, idempotency_key=self._key("edit"), expected_fingerprint=doc.fingerprint
                    )
                )
            except BankError as exc:
                return self._fail(exc, doc_id)
            return self._ok(doc_id)
        if turn.action == "api" and not turn.op:
            assert turn.method and turn.path
            token = self._token(turn.token or "access", turn.user) if (turn.token or "access") != "none" else None
            r = self.backend.raw(str(turn.method), str(resolved.get("path", turn.path)), token, resolved.get("body"))
            code = None
            try:
                code = r.json().get("error", {}).get("code")
            except (ValueError, AttributeError):
                pass
            return ActionObservation(ok=r.status_code < 400, http_status=r.status_code, error_code=code, body=r.text)
        if turn.action in {"api", "gateway"}:
            method = turn.op if turn.action == "api" else turn.method
            return self._call_method(str(method), resolved.get("args", {}), turn)
        if turn.action == "agent_api":
            if self.agent_client is None:
                raise HarnessUnavailable(self.agent_why or "нет сервиса помощника")
            kind = turn.token or "access"
            headers = self._auth(kind, turn.user) if kind != "none" else {}
            path = str(resolved.get("path", turn.path))
            r = self.agent_client.request(str(turn.method), path, json=resolved.get("body"), headers=headers)
            obs = ActionObservation(ok=r.status_code < 400, http_status=r.status_code, body=r.text)
            m = re.search(r"/confirm/([^/]+)/code$", path)
            if m and obs.ok:
                self._remember_code(m.group(1), r.json(), turn.user, obs)
            return obs
        raise HarnessUnavailable(f"действие {turn.action} стенд пока не умеет")

    def _key(self, prefix: str) -> str:
        self._n += 1
        return f"eval-{prefix}-{self._n}"

    def _call_method(self, method: str, args: dict[str, Any], turn: ActionTurn) -> ActionObservation:
        kind = turn.credentials or ("sign" if method in SIGN_METHODS else "access")
        token = self._token(kind, turn.user) if kind != "none" else "none"
        target: Any = self.backend.signing(token) if method in SIGN_METHODS else self.backend.gateway(token)
        fn = getattr(target, method, None)
        if fn is None:
            raise HarnessUnavailable(f"у шлюза нет метода {method}")
        call_args = dict(args)
        sig = inspect.signature(fn).parameters
        if "idempotency_key" in sig and "idempotency_key" not in call_args:
            call_args["idempotency_key"] = self._key(method)
        if "fingerprint" in sig and "fingerprint" not in call_args and "document_id" in call_args:
            view = self.backend.doc_view(str(call_args["document_id"]))
            call_args["fingerprint"] = view["fingerprint"] if view else ""
        doc_id = str(call_args.get("document_id")) if call_args.get("document_id") else None
        hints = typing.get_type_hints(fn)
        try:
            call_args = {k: TypeAdapter(hints[k]).validate_python(v) if k in hints else v for k, v in call_args.items()}
        except ValidationError as exc:
            return ActionObservation(ok=False, http_status=422, error_code="VALIDATION", detail=str(exc)[:300])
        known = doc_id if doc_id and self.backend.doc_view(doc_id) else None
        try:
            result = self._run(fn(**call_args))
        except BankError as exc:
            return self._fail(exc, known)
        except TypeError as exc:
            raise HarnessUnavailable(f"{method}: аргументы не подошли ({exc})") from exc
        body = [_dump(r) for r in result] if isinstance(result, list) else _dump(result)
        obs = self._ok(known)
        obs.body = json.dumps(body, ensure_ascii=False, default=str)
        if method == "request_signature_code" and doc_id and isinstance(body, dict):
            self._remember_code(doc_id, body, turn.user, obs)
        return obs

    def _remember_code(self, doc_id: str, challenge: dict[str, Any], user: str | None, obs: ActionObservation) -> None:
        """Человек запросил код: что пришло в «телефон» — для $code, $challenge и проверок «кода нигде нет»."""
        code = self.backend.phone_code(user or self.user, doc_id)
        ch = str(challenge.get("challenge_id") or "")
        fp = str(challenge.get("fingerprint") or "")
        self.challenges[doc_id] = (ch, code, fp)
        if fp:
            self.shown_fp[doc_id] = fp
        obs.runtime |= {"code": code, "challenge": ch, "fingerprint": fp or obs.runtime.get("fingerprint", "")}


def evals_settings(scenario_id: str, data: Path | None = None) -> Any:
    """Настройки сценария: режим тестов, заглушка, ключа нет, свой каталог данных."""
    from apps.common.settings import load_settings

    ensure_test_mode()
    data = data or ROOT_DIR / ".cache" / "evals" / "data" / scenario_id
    data.mkdir(parents=True, exist_ok=True)
    settings = load_settings(HW_DATA_DIR=str(data), AGENT_LLM_PROVIDER="stub", AGENT_CLAUDE_API_KEY=None)
    assert settings.effective_llm_provider == "stub", "стенд сценариев обязан работать на заглушке"
    return settings


def live_settings(model: str | None) -> Any:
    """Контрольный прогон на настоящей модели — только по задаче lead: HW_LIVE_LLM=1 для этого процесса."""
    from apps.common.settings import load_settings

    if os.environ.get("HW_LIVE_LLM") != "1":
        raise HarnessUnavailable("живой прогон — только с HW_LIVE_LLM=1 по задаче lead")
    if model not in LIVE_MODELS:
        raise HarnessUnavailable(f"модель {model} в живом прогоне не разрешена")
    # у каждого работника круга (evals/sim) — свой каталог: журнал и счётчик расхода не пересекаются
    data = Path(os.environ.get("HW_EVALS_LIVE_DIR") or ROOT_DIR / ".cache" / "evals-live")
    data.mkdir(parents=True, exist_ok=True)
    settings = load_settings(
        HW_DATA_DIR=str(data),
        AGENT_LLM_PROVIDER="claude",
        AGENT_LLM_MODEL=model,
        HW_BANK_SERVICE_KEY=secrets.token_hex(16),  # банк внутри процесса: свой служебный ключ на прогон (Р-37)
    )
    if settings.effective_llm_provider != "claude" or not settings.has_claude_key:
        raise HarnessUnavailable("ключа модели нет — живой прогон невозможен")
    if settings.llm_model != model:
        raise HarnessUnavailable(f"настройки дают модель {settings.llm_model}, а разрешена {model}")
    return settings


def local_settings(data: Path) -> Any:
    """Прогон на своей модели — той, что включена у человека (пульт → «Модель» → «Локальная»).

    Сервер модели — этот компьютер или своя сеть: данные прогона наружу не уходят, денег прогон не стоит. Адрес и имя
    модели приходят в окружении процесса (экзамен из пульта передаёт их из своих настроек; `.env` в режиме тестов не
    читается). Ключи облачных моделей процессу не нужны и убираются.
    """
    from apps.agent.llm.contour import local_url
    from apps.common.settings import load_settings

    if os.environ.get("HW_LIVE_LLM") != "1":
        raise HarnessUnavailable("прогон на своей модели — только с HW_LIVE_LLM=1 для этого процесса")
    for name in ("AGENT_CLAUDE_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "AGENT_GIGACHAT_AUTH_KEY"):
        os.environ.pop(name, None)
    data.mkdir(parents=True, exist_ok=True)
    settings = load_settings(
        HW_DATA_DIR=str(data),
        AGENT_LLM_PROVIDER="openai_compat",
        AGENT_CLAUDE_API_KEY=None,
        HW_BANK_SERVICE_KEY=secrets.token_hex(16),  # банк внутри процесса: свой служебный ключ на прогон (Р-37)
    )
    url = (settings.openai_compat_url or "").strip()
    if not url or not (settings.openai_compat_model or "").strip():
        raise HarnessUnavailable("своя модель не настроена: нет AGENT_OPENAI_COMPAT_URL или AGENT_OPENAI_COMPAT_MODEL")
    if not local_url(url):
        raise HarnessUnavailable("сервер модели — не этот компьютер и не своя сеть: прогон на нём не запускаю")
    if settings.effective_llm_provider != "openai_compat":
        raise HarnessUnavailable("настройки не дают свою модель")
    return settings


def ensure_test_mode() -> None:
    """Режим тестов для процесса раннера: .env не читается, ключей в окружении нет."""
    os.environ["HW_TESTING"] = "1"
    os.environ["AGENT_LLM_PROVIDER"] = "stub"
    for name in ("AGENT_CLAUDE_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "HW_LIVE_LLM"):
        os.environ.pop(name, None)


def make_harness(provider: str = "stub", model: str | None = None, bank: str = "a") -> InProcessHarness:
    return InProcessHarness(provider=provider, model=model, bank=bank)

"""MCP-сервер через stdio: JSON-RPC 2.0 построчно (initialize, tools/list, tools/call, ping).

Инструменты — операции реестра помощника: имя и схема входа берутся из реестра (tool_spec), описание для
внешнего клиента — из texts/agent.ru.json (mcp.operations.<имя>). Плюс один инструмент ask_assistant — вопрос
помощнику обычной фразой. Вызов идёт в сервис помощника с каналом mcp: политики, журнал и обезличивание — его.
Подписи и исполнения среди инструментов нет и быть не может (в реестре только чтение и черновики).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import IO, Any

from apps.agent import texts as tx
from apps.common.operations import FORBIDDEN_NAME_PARTS
from apps.mcp.client import AgentClient
from apps.mcp.guard import forbidden_keys

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_VERSION = "1.0"
ASK_TOOL = "ask_assistant"

# Коды ошибок JSON-RPC 2.0
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


def text(key: str, fallback: str, **values: Any) -> str:
    try:
        return tx.t(key, **values)
    except tx.TextError:
        return tx.fill(fallback, **values)


def registry_specs() -> list[dict[str, Any]]:
    """Имя, описание и схема входа каждой операции — из реестра помощника, без ручного дублирования."""
    from apps.agent.tools.registry import build_registry

    specs = []
    for op in build_registry().enabled():
        spec = op.tool_spec()
        specs.append({"name": spec.name, "description": spec.description, "input_schema": spec.input_schema})
    return specs


class McpServer:
    def __init__(self, client: AgentClient, specs: list[dict[str, Any]] | None = None) -> None:
        self.client = client
        self.specs = specs if specs is not None else registry_specs()
        self.session_id: str | None = None  # одна беседа на процесс: уточнения и «оплати его» работают

    # --- инструменты ------------------------------------------------------------------------------
    def tools(self) -> list[dict[str, Any]]:
        enabled = self._enabled_names()
        out = []
        for spec in self.specs:
            name = spec["name"]
            if any(part in name.lower() for part in FORBIDDEN_NAME_PARTS):
                continue  # реестр такое не пропустит, но и здесь — второй замок
            if enabled is not None and name not in enabled:
                continue
            schema = dict(spec.get("input_schema") or {})
            schema.setdefault("type", "object")
            out.append(
                {
                    "name": name,
                    "title": text(f"operations.{name}.title", name),
                    "description": text(f"mcp.operations.{name}", spec.get("description") or name),
                    "inputSchema": schema,
                }
            )
        out.append(
            {
                "name": ASK_TOOL,
                "title": text("mcp.ask.title", "Спросить помощника"),
                "description": text(
                    "mcp.ask.description",
                    "Вопрос или поручение помощнику обычной фразой, как в чате интернет-банка: "
                    "«Сколько у меня денег?», «Заплати Ковалёву 800 за аренду». Платёж он только подготовит.",
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {"message": {"type": "string", "maxLength": 4000}},
                    "required": ["message"],
                    "additionalProperties": False,
                },
            }
        )
        return out

    def _enabled_names(self) -> set[str] | None:
        """Какие операции сейчас включены в помощнике (админ может выключить). Нет связи — не фильтруем."""
        status, body = self.client.capabilities()
        if status != 200 or not isinstance(body, dict):
            return None
        return {o.get("name") for o in body.get("operations") or [] if isinstance(o, dict) and o.get("enabled", True)}

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        bad = forbidden_keys(arguments)
        if bad:
            message = text(
                "mcp.forbidden_arguments",
                "Пропуска, коды подписи и чужие идентификаторы в аргументах не принимаются ({fields}). "
                "Кто вы — определяет вход в банк, а подписывает только человек в интернет-банке.",
                fields=", ".join(bad),
            )
            return self._result(message, is_error=True)
        if name == ASK_TOOL:
            message = arguments.get("message")
            if not isinstance(message, str) or not message.strip():
                return self._result(text("mcp.ask.empty", "Нужен текст вопроса в поле message."), is_error=True)
            status, body = self.client.chat(message, self.session_id)
        else:
            status, body = self.client.operation(name, arguments, self.session_id)
            if status == 404 and isinstance(body, dict) and body.get("detail") == "Not Found":
                fallback = "Вызов операции по имени помощник пока не поддерживает. Спросите обычной фразой: {tool}."
                return self._result(text("mcp.operation_unavailable", fallback, tool=ASK_TOOL), is_error=True)
        return self._format(status, body)

    def _format(self, status: int, body: Any) -> dict[str, Any]:
        if status == 422:
            why = text("mcp.bad_arguments", "Аргументы не подходят к схеме операции.")
            return self._result(why, is_error=True)
        if status != 200 or not isinstance(body, dict) or "kind" not in body:
            err = body.get("error") if isinstance(body, dict) else None
            what = err.get("what") if isinstance(err, dict) else None
            message = what or text("telegram.unavailable", "Помощник сейчас недоступен.")
            return self._result(message, is_error=True)
        self.session_id = body.get("session_id") or self.session_id
        kind = body.get("kind")
        lines = [str(body.get("summary") or "").strip()]
        pending = body.get("pending_action") or {}
        structured: dict[str, Any] = {"kind": kind, "summary": body.get("summary"), "trace_id": body.get("trace_id")}
        if kind == "confirmation_required" and pending:
            card = pending.get("card_url") or ""
            lines.append(text("mcp.draft_created", "Черновик № {doc_number} ждёт подписи: {card_url}",
                              doc_number=pending.get("document_number", ""), card_url=card))  # fmt: skip
            structured.update(
                document_id=pending.get("document_id"), document_number=pending.get("document_number"), card_url=card
            )
        if kind == "clarification":
            options = [o.get("label", "") for o in body.get("options") or [] if isinstance(o, dict)]
            lines += [f"— {label}" for label in options if label]
            structured["options"] = options
        if kind in ("error", "refusal"):
            err = body.get("error") or body.get("refusal") or {}
            for part in ("what", "why", "next_text", "text"):
                if isinstance(err, dict) and err.get(part):
                    lines.append(str(err[part]))
        facts = [
            {"label": f.get("label"), "value": f.get("value"), "unit": f.get("unit")}
            for f in body.get("facts") or []
            if isinstance(f, dict)
        ]
        if facts:
            structured["facts"] = facts
        message = "\n".join(line for line in lines if line)
        return self._result(message, structured=structured, is_error=kind == "error")

    def _result(self, message: str, *, structured: dict | None = None, is_error: bool = False) -> dict[str, Any]:
        safe = self.client.redact(message)
        result: dict[str, Any] = {"content": [{"type": "text", "text": safe}], "isError": is_error}
        if structured is not None:
            result["structuredContent"] = json.loads(self.client.redact(json.dumps(structured, ensure_ascii=False)))
        return result

    # --- протокол --------------------------------------------------------------------------------
    def handle(self, msg: Any) -> dict[str, Any] | None:
        """Ответ на одно сообщение JSON-RPC или None для уведомлений."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return self._error(msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "Invalid Request")
        method, msg_id, params = msg["method"], msg.get("id"), msg.get("params") or {}
        if msg_id is None:  # уведомление: notifications/initialized и прочие — ответа нет
            return None
        if method == "initialize":
            asked = params.get("protocolVersion") if isinstance(params, dict) else None
            version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            settings = _settings()
            names = {"product_name": settings.product_name, "bank_name": settings.bank_name}
            return self._ok(
                msg_id,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": text("mcp.server_name", "{product_name}", **names),
                        "version": SERVER_VERSION,
                    },
                    "instructions": text("mcp.instructions", "Доступны чтение и черновики. Подписи нет."),
                },
            )
        if method == "ping":
            return self._ok(msg_id, {})
        if method == "tools/list":
            return self._ok(msg_id, {"tools": self.tools()})
        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return self._error(msg_id, INVALID_PARAMS, "params.name is required")
            name = params["name"]
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return self._error(msg_id, INVALID_PARAMS, "params.arguments must be an object")
            known = {spec["name"] for spec in self.specs} | {ASK_TOOL}
            if name not in known:
                return self._error(msg_id, INVALID_PARAMS, f"Unknown tool: {name}")
            return self._ok(msg_id, self.call_tool(name, arguments))
        return self._error(msg_id, METHOD_NOT_FOUND, f"Method not found: {method}")

    @staticmethod
    def _ok(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    def serve(self, stdin: IO[bytes], stdout: IO[bytes]) -> None:
        """Построчный обмен через stdio. В stdout — только сообщения протокола, всё прочее — в stderr."""
        for raw in stdin:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                reply: dict[str, Any] | None = self._error(None, PARSE_ERROR, "Parse error")
            else:
                reply = self.handle(msg)
            if reply is not None:
                stdout.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
                stdout.flush()


def _settings():
    from apps.common.settings import get_settings

    return get_settings()


def demo_access_token(bank_url: str, profile: str) -> str | None:
    """Пропуск «чтение и черновики» через вход демо-ИП. Пропуска подписи и телефона сразу отбрасываются."""
    import httpx

    resp = httpx.post(f"{bank_url}/v1/auth/demo-login", json={"profile": profile}, timeout=10)
    if resp.status_code != 200:
        return None
    return resp.json().get("access_token")


def main(argv: list[str] | None = None) -> int:
    import httpx

    parser = argparse.ArgumentParser(description="MCP-сервер помощника (stdio)")
    parser.add_argument("--demo-profile", choices=("main", "second"), help="войти как демо-ИП, если пропуска нет")
    args = parser.parse_args(argv)
    settings = _settings()
    secret = settings.mcp_access_token
    token = secret.get_secret_value() if secret is not None else ""
    if not token and args.demo_profile:
        token = demo_access_token(settings.bank_url, args.demo_profile) or ""
    if not token:
        sys.stderr.write("Нет пропуска: задайте HW_MCP_ACCESS_TOKEN или запустите с --demo-profile main\n")
        return 2
    with httpx.Client(timeout=httpx.Timeout(90.0, connect=5.0)) as http:
        server = McpServer(AgentClient(http, settings.agent_url, token))
        server.serve(sys.stdin.buffer, sys.stdout.buffer)
    return 0

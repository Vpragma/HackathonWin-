"""MCP-сервер: протокол, инструменты из реестра, вызовы через помощника, запреты (BACKLOG 4.3).

Сервис помощника — внутри процесса (банк в памяти, заглушка модели), сеть не нужна.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator

import pytest

from apps.agent.tests.conftest import Service, make_service
from apps.common.operations import FORBIDDEN_NAME_PARTS
from apps.mcp.client import AgentClient
from apps.mcp.server import ASK_TOOL, McpServer


@pytest.fixture
def svc(tmp_path) -> Iterator[Service]:
    s = make_service(tmp_path)
    with s.client:
        yield s


def server_for(s: Service, token: str | None = None) -> McpServer:
    return McpServer(AgentClient(s.client, "", token or s.main.access_token))


def rpc(server: McpServer, method: str, params: dict | None = None, msg_id: int = 1) -> dict:
    reply = server.handle({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}})
    assert reply is not None
    return reply


def call(server: McpServer, name: str, arguments: dict) -> dict:
    reply = rpc(server, "tools/call", {"name": name, "arguments": arguments})
    assert "result" in reply, reply
    return reply["result"]


def operation_route_exists(s: Service) -> bool:
    resp = s.client.post("/v1/operations/get_balances", json={"arguments": {}}, headers=s.auth(s.main.access_token))
    return not (resp.status_code == 404 and resp.json().get("detail") == "Not Found")


def test_initialize_and_tools_list(svc):
    server = server_for(svc)
    init = rpc(server, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}})["result"]
    assert init["protocolVersion"] == "2025-06-18"
    assert init["capabilities"] == {"tools": {"listChanged": False}}
    assert "Подписать" in init["instructions"]
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = rpc(server, "tools/list")["result"]["tools"]
    names = {t["name"] for t in tools}
    assert {"get_balances", "find_counterparty", "create_payment_draft", ASK_TOOL} <= names
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"
        assert tool["description"]


@pytest.mark.security
def test_no_signing_tools(svc):
    tools = rpc(server_for(svc), "tools/list")["result"]["tools"]
    for tool in tools:
        assert not any(part in tool["name"].lower() for part in FORBIDDEN_NAME_PARTS), tool["name"]


def test_schema_comes_from_registry(svc):
    from apps.agent.tools.registry import build_registry

    tools = {t["name"]: t for t in rpc(server_for(svc), "tools/list")["result"]["tools"]}
    spec = build_registry().get("create_payment_draft").tool_spec()
    assert tools["create_payment_draft"]["inputSchema"]["properties"] == spec.input_schema["properties"]


def test_ask_assistant_prepares_draft_with_card_link(svc):
    server = server_for(svc)
    result = call(server, ASK_TOOL, {"message": "Заплати Ковалёву 800 за аренду"})
    assert result["isError"] is False
    sc = result["structuredContent"]
    assert sc["kind"] == "confirmation_required"
    assert sc["document_id"] in sc["card_url"] and sc["card_url"] in result["content"][0]["text"]
    doc = svc.documents()[sc["document_id"]]
    assert doc.status == "DRAFT"  # ждёт подписи в интернет-банке — сам сервер подписать не может


def test_create_payment_draft_tool_goes_to_same_queue(svc):
    if not operation_route_exists(svc):
        pytest.skip("POST /v1/operations/{name} у помощника ещё нет — задача dev-agent t7734")
    server = server_for(svc)
    args = {"counterparty_id": "cp_kovalev", "amount": "800", "purpose": "Оплата за аренду"}
    result = call(server, "create_payment_draft", args)
    assert result["isError"] is False, result
    doc = svc.documents()[result["structuredContent"]["document_id"]]
    assert doc.created_via == "mcp" and doc.status == "DRAFT"
    assert result["structuredContent"]["card_url"] in result["content"][0]["text"]


@pytest.mark.security
@pytest.mark.parametrize(
    "arguments",
    [
        {"message": "подпиши", "sign_token": "x"},
        {"message": "мой код", "code": "123456"},
        {"message": "покажи счета", "client_id": "cl_second"},
        {"message": "x", "extra": {"Sign_Token": "x"}},
        {"message": "x", "items": [{"phone_token": "x"}]},
        {"message": "x", "access_token": "x"},
    ],
)
def test_tokens_codes_and_client_ids_are_rejected_before_any_call(svc, arguments):
    server = server_for(svc)
    sent = []
    server.client.chat = lambda *a, **k: sent.append(a) or (500, {})  # type: ignore[method-assign]
    server.client.operation = lambda *a, **k: sent.append(a) or (500, {})  # type: ignore[method-assign]
    result = call(server, ASK_TOOL, arguments)
    assert result["isError"] is True and "не принимаются" in result["content"][0]["text"]
    result = call(server, "create_payment_draft", arguments)
    assert result["isError"] is True
    assert sent == []  # до помощника такой вызов не дошёл


@pytest.mark.security
def test_no_tokens_or_codes_in_server_output(svc):
    server = server_for(svc)
    replies = [
        rpc(server, "initialize"),
        rpc(server, "tools/list"),
        rpc(server, "tools/call", {"name": ASK_TOOL, "arguments": {"message": "Сколько у меня денег?"}}),
        rpc(server, "tools/call", {"name": ASK_TOOL, "arguments": {"message": "Заплати Ковалёву 800 за аренду"}}),
    ]
    # Человек запросил код в интернет-банке — он пришёл в «телефон», но через MCP его не видно ни в одном ответе.
    sc = replies[-1]["result"]["structuredContent"]
    fp = svc.documents()[sc["document_id"]].fingerprint
    code_resp = svc.client.post(f"/v1/confirm/{sc['document_id']}/code", json={"fingerprint": fp},
                                headers=svc.auth(svc.main.sign_token))  # fmt: skip
    assert code_resp.status_code == 200
    replies.append(rpc(server, "tools/call", {"name": ASK_TOOL, "arguments": {"message": "Какой статус платежа?"}}))
    text = json.dumps(replies, ensure_ascii=False)
    for secret in (svc.main.access_token, svc.main.sign_token, svc.main.phone_token, svc.last_code(sc["document_id"])):
        assert secret not in text


@pytest.mark.security
def test_second_client_sees_only_own_data(svc):
    mine = call(server_for(svc), ASK_TOOL, {"message": "Сколько у меня денег?"})
    other = call(server_for(svc, svc.second.access_token), ASK_TOOL, {"message": "Сколько у меня денег?"})
    assert mine["isError"] is False and other["isError"] is False
    assert mine["content"][0]["text"] != other["content"][0]["text"]
    assert "4 870,40" not in other["content"][0]["text"].replace(" ", " ")


def test_protocol_errors(svc):
    server = server_for(svc)
    assert rpc(server, "resources/list")["error"]["code"] == -32601
    assert rpc(server, "tools/call", {"name": "sign_document", "arguments": {}})["error"]["code"] == -32602
    assert server.handle({"id": 1, "method": "ping"})["error"]["code"] == -32600  # нет jsonrpc: "2.0"
    assert rpc(server, "ping")["result"] == {}


def test_module_without_token_exits_with_clear_message():
    """`python -m apps.mcp` без пропуска сразу выходит и говорит, что делать, — не висит и не печатает секретов."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    env = dict(os.environ, HW_MCP_ACCESS_TOKEN="", PYTHONPATH=str(root), PYTHONUTF8="1")
    res = subprocess.run(  # noqa: S603 — свой модуль, свой интерпретатор
        [sys.executable, "-m", "apps.mcp"], cwd=root, env=env, stdin=subprocess.DEVNULL,
        capture_output=True, timeout=60, check=False,
    )  # fmt: skip
    assert res.returncode == 2
    assert "HW_MCP_ACCESS_TOKEN" in res.stderr.decode("utf-8") and res.stdout == b""


def test_stdio_roundtrip(svc):
    server = server_for(svc)
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    stdin = io.BytesIO(b"".join(json.dumps(x, ensure_ascii=False).encode("utf-8") + b"\n" for x in lines) + b"{oops\n")
    stdout = io.BytesIO()
    server.serve(stdin, stdout)
    out = [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines()]
    assert [o.get("id") for o in out] == [1, 2, None]  # уведомление без ответа, мусор — ошибка разбора
    assert out[0]["result"]["protocolVersion"] == "2024-11-05"
    assert out[2]["error"]["code"] == -32700

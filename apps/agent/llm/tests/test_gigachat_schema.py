"""Описание операций для GigaChat (02.12 15:21: сервер отвечал 422 «Type properties.amount.type is wrong»): у поля один
тип, без anyOf и $ref — и так у всех операций реестра."""

# ruff: noqa: E501  — схемы одной строкой

from __future__ import annotations

import json

from apps.agent.llm.gigachat import DEFAULT_API_URL, plain_schema


def _walk(node: object) -> list[dict]:
    out = []
    if isinstance(node, dict):
        out.append(node)
        for v in node.values():
            out += _walk(v)
    elif isinstance(node, list):
        for v in node:
            out += _walk(v)
    return out


def test_optional_becomes_single_type() -> None:
    raw = {"type": "object", "properties": {"amount": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None, "description": "Сумма"},
                                            "n": {"type": ["integer", "null"]}}, "required": []}  # fmt: skip
    got = plain_schema(raw)
    assert got["properties"]["amount"] == {"type": "string", "description": "Сумма"}
    assert got["properties"]["n"] == {"type": "integer"}


def test_every_registry_operation_is_plain() -> None:
    from apps.agent.tools.registry import build_registry

    for spec in build_registry().tool_specs():
        op = spec
        schema = plain_schema(spec.input_schema)
        for node in _walk(schema):
            assert "anyOf" not in node and "oneOf" not in node and "$ref" not in node, (op.name, json.dumps(node, ensure_ascii=False)[:200])
            if "type" in node:
                assert isinstance(node["type"], str), (op.name, node)


def test_official_api_address() -> None:
    assert DEFAULT_API_URL == "https://gigachat.devices.sberbank.ru/api/v1"

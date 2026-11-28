"""Фразы для заглушки модели: по три на операцию второй волны — из каталога редактора
(texts/agent.ru.json → catalog.operations[N].examples: обычная, разговорная, по-белорусски или с опечаткой).

`PHRASES` — имя операции → фразы. Подключает dev-agent в правилах заглушки (Р-45).
"""

from __future__ import annotations

from apps.agent import texts


def _load() -> dict[str, list[str]]:
    from apps.agent.tools.wave2 import OPERATIONS

    names = {op.name for op in OPERATIONS}
    catalog = texts.node("catalog.operations")
    out: dict[str, list[str]] = {}
    for item in catalog.values():
        if isinstance(item, dict) and item.get("op") in names:
            out[item["op"]] = [str(x) for x in item.get("examples", [])][:3]
    return out


PHRASES: dict[str, list[str]] = _load()

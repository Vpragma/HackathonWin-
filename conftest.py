"""Общие правила для всех тестов проекта. Владелец — lead.

Этот файл pytest читает раньше любых тестов. Он делает три вещи:
1. Включает режим тестов: файл `.env` не читается, модель — заглушка. Случайный тест не потратит деньги.
2. Убирает из окружения ключи, чтобы ни один клиент не нашёл их сам.
3. Держит кэши и временные файлы внутри проекта: в имени пользователя Windows есть кириллица.

Настоящую модель включает только переменная HW_LIVE_LLM=1 — её ставит tester по задаче от lead.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

os.environ["HW_TESTING"] = "1"
os.environ.setdefault("PYTHONUTF8", "1")

# Ключ продукта передаётся клиенту только явно. Эти переменные тестам не нужны и опасны.
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)

if os.environ.get("HW_LIVE_LLM") != "1":
    os.environ["AGENT_LLM_PROVIDER"] = "stub"
    os.environ.pop("AGENT_CLAUDE_API_KEY", None)

_tmp = ROOT / ".cache" / "tmp"
_tmp.mkdir(parents=True, exist_ok=True)
for _name in ("TMP", "TEMP", "TMPDIR"):
    os.environ[_name] = str(_tmp)

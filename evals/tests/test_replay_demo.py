"""Показ без сети (docs/14, раздел 2; пункт 9.8): сквозной путь показа — остаток, платёж Ковалёву, подпись кодом,
статус, отмена — проходит в режиме повтора, когда сеть выключена. Модель не вызывается: ответы — из
demo/replay/, незнакомое — встроенные правила; банк, проверки и подпись — настоящие (в процессе).
"""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from apps.agent.llm.factory import REPLAY_DIR
from apps.agent.llm.replay import ReplayStore

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def _guard(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Выключить сеть: любое соединение не с этим компьютером — ошибка (и запись, куда пытались)."""
    tried: list[str] = []
    real_connect = socket.socket.connect
    real_create = socket.create_connection

    def connect(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in LOOPBACK:
            tried.append(str(host))
            raise OSError("сеть выключена: проверка режима повтора")
        return real_connect(self, address)

    def create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        if address[0] not in LOOPBACK:
            tried.append(str(address[0]))
            raise OSError("сеть выключена: проверка режима повтора")
        return real_create(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    return tried


def test_demo_has_recorded_model_answers() -> None:
    assert len(ReplayStore(REPLAY_DIR)) >= 10, "ответы модели для показа не записаны: start.bat --record"


@pytest.mark.timeout(900)
def test_demo_path_runs_in_replay_mode_without_network(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from evals.run import main
    from evals.runner.report import REPORT_MD

    before = REPORT_MD.read_bytes() if REPORT_MD.exists() else b""
    tried = _guard(monkeypatch)
    # отчёт — во временный каталог: иначе прогон одного сценария затирал таблицу всего набора (evals/report.md)
    args = ["--provider", "replay", "--id", "C-01", "--stage", "5", "--report-dir", str(tmp_path)]
    assert main(args) == 0
    assert tried == [], f"в режиме повтора были попытки выйти в сеть: {tried}"
    assert (REPORT_MD.read_bytes() if REPORT_MD.exists() else b"") == before, "тест переписал отчёт набора"


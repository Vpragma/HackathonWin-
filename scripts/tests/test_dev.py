"""scripts/dev.py и scripts/reset_demo.py: запуск, занятый порт, падение сервиса, сброс.

Сервисы здесь поддельные, в каталоге теста, на свободном порту: настоящие порты человека не трогаем.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest

from scripts import dev, reset_demo

# Тот же модуль, что видят dev.py и reset_demo.py (они импортируют его по короткому имени).
hwcommon = dev.hw

HEALTHY_APP = """from fastapi import FastAPI

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}
"""

BROKEN_APP = """raise RuntimeError("сломан нарочно")
app = None
"""

RESET_MODULE = """from pathlib import Path


def reset(data_dir: Path) -> str:
    (data_dir / "seed.txt").write_text("исходные данные", encoding="utf-8")
    return "исходные данные записаны"
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_service(tmp_path, monkeypatch):
    """Подменяем таблицу сервисов на один поддельный и уводим журналы и данные в каталог теста."""
    app_dir = tmp_path / "сервис с пробелом"  # русские буквы и пробел в пути — как у человека
    app_dir.mkdir()
    svc = hwcommon.Service("fake", str(app_dir), 0, "Тестовый сервис", "HW_FAKE_URL")
    monkeypatch.setattr(hwcommon, "SERVICES", (svc,))
    monkeypatch.setattr(hwcommon.Profile, "logs_dir", property(lambda self: tmp_path / "logs"))
    monkeypatch.setattr(hwcommon.Profile, "data_dir", property(lambda self: tmp_path / "data"))
    monkeypatch.setenv("HW_PORT_BASE", str(free_port()))
    return app_dir


def test_find_entry_variants(tmp_path):
    (tmp_path / "main.py").write_text("app: FastAPI = FastAPI()\n", encoding="utf-8")
    assert dev.find_entry(tmp_path) == ("main", "app", False)
    (tmp_path / "main.py").write_text("def create_app():\n    ...\n", encoding="utf-8")
    assert dev.find_entry(tmp_path) == ("main", "create_app", True)
    (tmp_path / "main.py").write_text("# пусто\n", encoding="utf-8")
    assert dev.find_entry(tmp_path) is None


def test_profiles():
    assert hwcommon.current_profile(env={}).is_human
    human = hwcommon.current_profile(env={})
    assert (human.port_base, human.web_port, human.name) == (8100, 5173, "demo")
    web = hwcommon.current_profile("dev-web")
    assert (web.port_base, web.web_port) == (8230, 8235)
    assert hwcommon.current_profile(env={"HW_PORT_BASE": "8260"}).name == "devops"
    with pytest.raises(ValueError):
        hwcommon.current_profile("nobody")
    ports = sorted(human.port(s) for s in hwcommon.SERVICES)
    assert ports == [8100, 8101, 8102, 8103]  # порты человека из CLAUDE.md


def test_service_env_has_addresses_and_stub():
    env = dev.service_env(hwcommon.profile_for_base(8260), stub=True)
    assert env["HW_BANK_URL"] == env["AGENT_BANK_URL"] == "http://127.0.0.1:8260"
    assert env["HW_AGENT_URL"] == "http://127.0.0.1:8261"
    assert env["HW_WEB_URL"] == "http://localhost:8265"
    assert env["AGENT_LLM_PROVIDER"] == "stub"
    assert env["PYTHONUTF8"] == "1"


def test_check_mode_starts_and_stops(fake_service, capsys):
    (fake_service / "main.py").write_text(HEALTHY_APP, encoding="utf-8")
    port = int(os.environ["HW_PORT_BASE"])
    assert dev.main(["--check", "--only", "fake"]) == 0
    out = capsys.readouterr().out
    assert "готов: Тестовый сервис" in out
    assert out.strip().splitlines()[-1] == "DEV=OK"
    assert not hwcommon.port_busy(port), "после --check сервис должен быть погашен"


def test_busy_port_gives_clear_message(fake_service, capsys):
    (fake_service / "main.py").write_text(HEALTHY_APP, encoding="utf-8")
    port = int(os.environ["HW_PORT_BASE"])
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", port))
        holder.listen(1)
        assert dev.main(["--check", "--only", "fake"]) == 2
    out = capsys.readouterr().out
    assert f"порт {port}" in out and "Тестовый сервис" in out
    assert out.strip().splitlines()[-1] == "DEV=FAIL"


def test_broken_service_reports_log(fake_service, capsys):
    (fake_service / "main.py").write_text(BROKEN_APP, encoding="utf-8")
    assert dev.main(["--check", "--only", "fake"]) == 1
    out = capsys.readouterr().out
    assert "остановился при запуске" in out
    assert "сломан нарочно" in out  # хвост журнала показан человеку


def test_nothing_to_start(fake_service, capsys):
    assert dev.main(["--check", "--only", "fake"]) == 3
    assert "Запускать пока нечего" in capsys.readouterr().out


def test_reset_calls_service_module(fake_service, tmp_path, capsys):
    (fake_service / "reset.py").write_text(RESET_MODULE, encoding="utf-8")
    assert reset_demo.main([]) == 0
    out = capsys.readouterr().out
    assert "сброшено: Тестовый сервис — исходные данные записаны" in out
    assert out.strip().splitlines()[-1] == "RESET=OK"
    seed: Path = tmp_path / "data" / "fake" / "seed.txt"
    assert seed.read_text(encoding="utf-8") == "исходные данные"


def test_reset_without_modules_is_ok(fake_service, capsys):
    assert reset_demo.main([]) == 0
    out = capsys.readouterr().out
    assert "нечего сбрасывать" in out and out.strip().endswith("RESET=OK")

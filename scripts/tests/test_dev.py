"""scripts/dev.py и scripts/reset_demo.py: запуск, занятый порт, падение сервиса, сброс.

Сервисы здесь поддельные, в каталоге теста, на свободном порту: настоящие порты человека не трогаем.
"""

from __future__ import annotations

import os
import random
import socket
import subprocess
import time
from pathlib import Path

import pytest

from scripts import dev

# Те же модули, что видит dev.py: скрипты импортируют друг друга по короткому имени, а не как scripts.*.
hwcommon = dev.hw
reset_demo = dev.reset_demo

HEALTHY_APP = """from fastapi import FastAPI

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}
"""

BROKEN_APP = """raise RuntimeError("сломан нарочно")
app = None
"""

SERVICE_RESET_APP = """from fastapi import FastAPI, Header, HTTPException

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/_service/reset")
def reset(x_service_key: str | None = Header(default=None)):
    if x_service_key != "k1":
        raise HTTPException(status_code=403)
    return {"status": "ok", "detail": "база пересоздана"}
"""

RESET_MODULE = """from pathlib import Path


def reset(data_dir: Path) -> str:
    (data_dir / "seed.txt").write_text("исходные данные", encoding="utf-8")
    return "исходные данные записаны"
"""


def free_port() -> int:
    """Свободный порт вне динамического диапазона Windows (49152+): там порты разбирают исходящие соединения."""
    rng = random.Random()
    for _ in range(200):
        port = rng.randrange(20000, 40000)
        if not hwcommon.port_busy(port):
            return port
    raise RuntimeError("нет свободного порта")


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
    monkeypatch.setattr(reset_demo, "SCAN_EXTRA_APPS", False)  # настоящие apps/* в тесте не трогаем
    return app_dir


def test_find_entry_variants(tmp_path):
    (tmp_path / "main.py").write_text("app: FastAPI = FastAPI()\n", encoding="utf-8")
    assert dev.find_entry(tmp_path) == ("main", str(tmp_path), "app", False)
    (tmp_path / "main.py").write_text("def create_app():\n    ...\n", encoding="utf-8")
    assert dev.find_entry(tmp_path) == ("main", str(tmp_path), "create_app", True)
    (tmp_path / "main.py").write_text("# пусто\n", encoding="utf-8")
    assert dev.find_entry(tmp_path) is None


def test_find_entry_package_inside_hyphen_dir(tmp_path):
    """Банк Б по решению Р-22: каталог apps/mockbank-b, пакет внутри — mockbank_b."""
    pkg = tmp_path / "mockbank-b" / "mockbank_b"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "main.py").write_text("app = create_app()\n", encoding="utf-8")
    expected = ("mockbank_b.main", str(tmp_path / "mockbank-b"), "app", False)
    assert dev.find_entry(tmp_path / "mockbank-b") == expected


def test_find_entry_real_package_layout():
    """Каталог-пакет в apps/ запускается по полному имени модуля, без --app-dir."""
    found = hwcommon.module_candidates(hwcommon.ROOT / "apps" / "common", ("settings.py",))
    assert found and found[0][:2] == ("apps.common.settings", "")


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
    assert ports == [8100, 8101, 8102, 8103, 8104]  # порты человека из CLAUDE.md; 8104 — банк из ТЗ (оболочка /tz)


def test_service_env_has_addresses_and_stub():
    env = dev.service_env(hwcommon.profile_for_base(8260), stub=True)
    assert env["HW_BANK_URL"] == env["AGENT_BANK_URL"] == "http://127.0.0.1:8260"
    assert env["HW_AGENT_URL"] == "http://127.0.0.1:8261"
    assert env["HW_WEB_URL"] == "http://localhost:8265"
    assert env["AGENT_LLM_PROVIDER"] == "stub"
    assert env["PYTHONUTF8"] == "1"
    assert env["HW_DEMO_CONSOLE"] == "1"


@pytest.mark.security
def test_only_human_launch_gets_live_profile():
    """Р-42: настоящая модель — только в профилях demo и public. Запуск роли и проверки — свой профиль."""
    human = dev.service_env(hwcommon.profile_for_base(8100), stub=False)
    assert human["HW_PROFILE"] == "demo"
    for base in (8200, 8210, 8240, 8260):
        assert dev.service_env(hwcommon.profile_for_base(base), stub=False)["HW_PROFILE"] not in ("demo", "public")


@pytest.mark.security
def test_service_key_is_random_per_run(monkeypatch):
    """Р-37: у служебного ключа нет значения из репозитория — каждый запуск получает свой."""
    monkeypatch.delenv("HW_BANK_SERVICE_KEY", raising=False)
    profile = hwcommon.profile_for_base(8260)
    first = dev.service_env(profile, stub=True)["HW_BANK_SERVICE_KEY"]
    second = dev.service_env(profile, stub=True)["HW_BANK_SERVICE_KEY"]
    assert first != second and len(first) >= 24
    assert first != "hw-dev-service-key"
    assert dev.service_env(profile, stub=True, console=False)["HW_DEMO_CONSOLE"] == "0"
    monkeypatch.setenv("HW_BANK_SERVICE_KEY", "своё-значение")
    assert dev.service_env(profile, stub=True)["HW_BANK_SERVICE_KEY"] == "своё-значение"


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


def test_second_start_does_not_spawn(fake_service, capsys):
    """Повторный двойной клик по start.bat, пока работает первый запуск, ничего не запускает."""
    (fake_service / "main.py").write_text(HEALTHY_APP, encoding="utf-8")
    profile = hwcommon.current_profile()
    dev.write_running(profile, "http://localhost:5999", [])  # «первый запуск» — этот же живой процесс
    port = int(os.environ["HW_PORT_BASE"])
    assert dev.main(["--only", "fake", "--no-browser"]) == 0
    out = capsys.readouterr().out
    assert "уже запущен" in out and "http://localhost:5999" in out
    assert not hwcommon.port_busy(port), "второй запуск не должен поднимать сервисы"
    dev.clear_running(profile)
    assert not dev.state_path(profile).exists()


def test_stale_state_is_ignored(fake_service, capsys):
    """Окно закрыли аварийно и файл остался — следующий запуск работает как обычно."""
    profile = hwcommon.current_profile()
    profile.logs_dir.mkdir(parents=True, exist_ok=True)
    dev.state_path(profile).write_text('{"pid": 999999999, "address": "x"}', encoding="utf-8")
    assert dev.read_running(profile) is None
    assert hwcommon.pid_alive(os.getpid())
    assert not hwcommon.pid_alive(999999999)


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


def test_reset_running_service_over_http(fake_service, monkeypatch, capsys):
    """Запущенный банк сбрасывается через POST /_service/reset со служебным ключом."""
    (fake_service / "main.py").write_text(SERVICE_RESET_APP, encoding="utf-8")
    bank = hwcommon.Service("mockbank", str(fake_service), 0, "Банк А", "HW_BANK_URL")
    monkeypatch.setattr(hwcommon, "SERVICES", (bank,))
    port = int(os.environ["HW_PORT_BASE"])
    python, _ = hwcommon.tools_python()
    args = [python, "-m", "uvicorn", "--app-dir", str(fake_service), "main:app", "--port", str(port)]
    proc = subprocess.Popen(
        [*args, "--host", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=hwcommon.base_env(),
        **hwcommon.group_kwargs(),
    )
    try:
        deadline = time.monotonic() + 30
        while dev.http_alive(f"http://127.0.0.1:{port}/health") is None:
            assert proc.poll() is None and time.monotonic() < deadline, "тестовый сервис не поднялся"
            time.sleep(0.3)
        # Ключа нет и единого адреса нет — сбросить работающий сервис нечем, об этом и говорим.
        monkeypatch.delenv(reset_demo.SERVICE_KEY_VAR, raising=False)
        assert reset_demo.main([]) == 1
        assert "Остановите проект и повторите" in capsys.readouterr().out
        # Чужой ключ — банк отказал, это видно в сообщении.
        monkeypatch.setenv(reset_demo.SERVICE_KEY_VAR, "wrong")
        assert reset_demo.main([]) == 1
        assert "служебный ключ не подошёл" in capsys.readouterr().out
        # Ключ этого запуска — сброшено.
        monkeypatch.setenv(reset_demo.SERVICE_KEY_VAR, "k1")
        assert reset_demo.main([]) == 0
        assert "через работающий сервис: база пересоздана" in capsys.readouterr().out
    finally:
        hwcommon.kill_tree(proc)
    assert not hwcommon.port_busy(port)


def test_agent_journal_reset_without_module(fake_service, tmp_path, monkeypatch, capsys):
    """Пока у помощника нет reset.py: стираются только файлы журнала, учёт расхода и прочее остаётся."""
    agent = hwcommon.Service("agent", str(fake_service), 1, "Помощник", "HW_AGENT_URL")
    monkeypatch.setattr(hwcommon, "SERVICES", (agent,))
    data = tmp_path / "data" / "agent"
    data.mkdir(parents=True)
    for name in ("journal.db", "journal.jsonl", "llm_spend.json", "чужой.txt"):
        (data / name).write_text("x", encoding="utf-8")
    assert reset_demo.main([]) == 0
    out = capsys.readouterr().out
    assert "сброшено: Помощник — удалено: journal.db, journal.jsonl; оставлено: llm_spend.json" in out
    assert sorted(p.name for p in data.iterdir()) == ["llm_spend.json", "чужой.txt"]


def test_first_run_prepares_data_once(fake_service, tmp_path, capsys):
    """start.bat при первом запуске сам готовит демо-данные; дальше — только по --reset."""
    (fake_service / "reset.py").write_text(RESET_MODULE, encoding="utf-8")
    profile = hwcommon.current_profile()
    assert dev.prepare_data(profile) is True
    assert "Первый запуск" in capsys.readouterr().out
    (tmp_path / "data" / "mockbank").mkdir(parents=True)  # банк уже создал свои данные
    assert dev.prepare_data(profile) is False
    assert dev.prepare_data(profile, force=True) is True
    assert "Сбрасываю демо-данные" in capsys.readouterr().out


def test_reset_without_modules_is_ok(fake_service, capsys):
    assert reset_demo.main([]) == 0
    out = capsys.readouterr().out
    assert "нечего сбрасывать" in out and out.strip().endswith("RESET=OK")

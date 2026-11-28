"""Запуск всего проекта одной командой: банк, помощник, реестры и интерфейс — один адрес в браузере.

    py scripts/dev.py                  # человек: порты 8100–8103 и 5173, браузер откроется сам
    py scripts/dev.py --role dev-web   # роль: порты от её базы (8230…, интерфейс 8235)
    py scripts/dev.py --check          # поднять, убедиться, что всё отвечает, погасить; итог DEV=OK|FAIL
    py scripts/dev.py --stub           # модель-заглушка, даже если ключ есть
    py scripts/dev.py --release        # интерфейс из готовой сборки apps/web/dist через scripts/serve.py

Чего ещё нет в проекте, скрипт пропускает с пометкой. Занятый порт — понятное сообщение и выход без запуска.
Журналы сервисов — logs/<профиль>/<сервис>.log. Остановить — Ctrl+C или закрыть окно.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
ENTRY_FILES = ("main.py", "app.py", "server.py")
PY_READY_S = 60
WEB_READY_S = 120


@dataclass
class Unit:
    """Что запускаем: сервис на Python или интерфейс."""

    name: str
    title: str
    port: int
    url: str  # адрес для проверки готовности
    public_url: str  # адрес для людей
    args: list[str] = field(default_factory=list)
    cwd: Path = ROOT
    ready_s: int = PY_READY_S
    health_path: str = "/health"
    proc: subprocess.Popen | None = None
    log_path: Path | None = None
    log_file: object | None = None


@dataclass
class Missing:
    title: str
    why: str


# --- Что есть в проекте -----------------------------------------------------------------------------
def find_entry(app_dir: Path) -> tuple[str, str, bool] | None:
    """(модуль, объект, это фабрика?) для uvicorn или None, если сервиса ещё нет."""
    for fname in ENTRY_FILES:
        path = app_dir / fname
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^app\s*(:[^=\n]+)?=", text, re.MULTILINE):
            return path.stem, "app", False
        if re.search(r"^def create_app\(", text, re.MULTILINE):
            return path.stem, "create_app", True
    return None


def python_unit(svc: hw.Service, profile: hw.Profile, python: str) -> Unit | Missing:
    app_dir = ROOT / svc.app_dir
    if not app_dir.is_dir():
        # Имя с подчёркиванием вместо дефиса тоже годится: apps/mockbank_b.
        alt = ROOT / svc.app_dir.replace("-", "_")
        if alt.is_dir():
            app_dir = alt
        else:
            return Missing(svc.title, f"ещё не написан ({svc.app_dir})")
    entry = find_entry(app_dir)
    if entry is None:
        return Missing(svc.title, f"нет {hw.rel(app_dir)}/main.py с объектом app")
    stem, attr, factory = entry
    port = profile.port(svc)
    args = [python, "-m", "uvicorn"]
    if (app_dir / "__init__.py").is_file() and app_dir.name.isidentifier():
        args.append(f"apps.{app_dir.name}.{stem}:{attr}")
    else:
        args += ["--app-dir", hw.rel(app_dir), f"{stem}:{attr}"]
    if factory:
        args.append("--factory")
    args += ["--host", "127.0.0.1", "--port", str(port), "--no-access-log"]
    url = profile.url(svc)
    return Unit(svc.name, svc.title, port, url, url, args)


def web_unit(profile: hw.Profile, python: str, release: bool) -> Unit | Missing:
    web = ROOT / hw.WEB_DIR
    title = "Интерфейс"
    port = profile.web_port
    url = f"http://127.0.0.1:{port}"
    if not (web / "package.json").is_file():
        return Missing(title, f"ещё не написан ({hw.WEB_DIR})")
    serve = ROOT / "scripts" / "serve.py"
    dist = web / "dist" / "index.html"
    has_modules = (web / "node_modules").is_dir()
    if release or not has_modules:
        if dist.is_file() and serve.is_file():
            args = [python, str(serve), "--port", str(port)]
            return Unit("web", title + " (сборка)", port, url, profile.web_url, args, ready_s=PY_READY_S,
                        health_path="/")  # fmt: skip
        if release:
            return Missing(title, "нет сборки apps/web/dist — выполните npm run build в apps/web")
        return Missing(title, "зависимости не установлены: npm install --no-audit --no-fund в apps/web")
    npm = shutil.which("npm")
    if npm is None:
        return Missing(title, "не найден npm (нужен Node.js LTS)")
    try:
        scripts = json.loads((web / "package.json").read_text(encoding="utf-8-sig")).get("scripts") or {}
    except (OSError, ValueError):
        scripts = {}
    if "dev" not in scripts:
        return Missing(title, "в apps/web/package.json нет скрипта dev")
    args = [npm, "run", "dev", "--", "--port", str(port), "--strictPort", "--host", "127.0.0.1"]
    return Unit("web", title, port, url, profile.web_url, args, cwd=web, ready_s=WEB_READY_S, health_path="/")


# --- Запуск и остановка -----------------------------------------------------------------------------
def http_alive(url: str, timeout: float = 2.0) -> int | None:
    """Код ответа, если сервер отвечает (любой код, даже 404), иначе None."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 — только свои локальные адреса
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (urllib.error.URLError, OSError, ValueError):
        return None


def start(unit: Unit, env: dict[str, str], logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    unit.log_path = logs_dir / f"{unit.name}.log"
    unit.log_file = open(unit.log_path, "wb")  # noqa: SIM115 — живёт, пока живёт сервис
    unit.proc = subprocess.Popen(
        unit.args,
        cwd=str(unit.cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=unit.log_file,
        stderr=subprocess.STDOUT,
        **hw.group_kwargs(),
    )


def stop_all(units: list[Unit]) -> None:
    for unit in reversed(units):
        if unit.proc is not None:
            hw.kill_tree(unit.proc)
        if unit.log_file is not None:
            with contextlib.suppress(OSError):
                unit.log_file.close()  # type: ignore[attr-defined]


def log_tail(unit: Unit, lines: int = 25) -> str:
    if unit.log_path is None or not unit.log_path.is_file():
        return ""
    with contextlib.suppress(OSError):
        if unit.log_file is not None:
            unit.log_file.flush()  # type: ignore[attr-defined]
    text = unit.log_path.read_bytes().decode("utf-8", errors="replace")
    return hw.tail(text, lines)


def wait_ready(units: list[Unit]) -> list[tuple[Unit, str]]:
    """Ждём, пока каждый сервис ответит по HTTP. Возвращаем список (сервис, что не так)."""
    pending = {u.name: u for u in units}
    failed: list[tuple[Unit, str]] = []
    started = time.monotonic()
    while pending:
        for name, unit in list(pending.items()):
            code = unit.proc.poll() if unit.proc else None
            if code is not None:
                failed.append((unit, f"остановился при запуске (код {code})"))
                del pending[name]
                continue
            if http_alive(unit.url + unit.health_path, timeout=1.5) is not None:
                print(f"  готов: {unit.title} — {unit.public_url}", flush=True)
                del pending[name]
                continue
            if time.monotonic() - started > unit.ready_s:
                failed.append((unit, f"не ответил за {unit.ready_s} с"))
                del pending[name]
        if pending:
            time.sleep(0.5)
    return failed


def probe(units: list[Unit]) -> list[str]:
    """Проверочные запросы для --check: /health сервисов и главная страница интерфейса."""
    problems = []
    for unit in units:
        code = http_alive(unit.url + unit.health_path, timeout=5)
        if code is None or code >= 400:
            problems.append(f"{unit.title}: {unit.health_path} ответил {code}")
    return problems


def busy_ports(units: list[Unit]) -> list[Unit]:
    return [u for u in units if hw.port_busy(u.port)]


def print_busy(busy: list[Unit], profile: hw.Profile) -> None:
    print("Не могу запустить: заняты порты.")
    for unit in busy:
        print(f"  порт {unit.port} — нужен для «{unit.title}»")
    if profile.is_human:
        print("Похоже, проект уже запущен в другом окне. Закройте то окно и запустите start.bat снова.")
        print("Если другого окна нет — перезагрузите компьютер: порт освободится.")
    else:
        print(f"Похоже, остался прошлый запуск роли {profile.name} или порт занят другой ролью.")


def service_env(profile: hw.Profile, stub: bool) -> dict[str, str]:
    data = profile.data_dir
    extra = {
        "HW_PORT_BASE": str(profile.port_base),
        "HW_PROFILE": profile.name,
        "HW_DATA_DIR": str(data),
        "HW_WEB_URL": profile.web_url,
        "AGENT_DATA_DIR": str(data / "agent"),
    }
    for svc in hw.SERVICES:
        extra[svc.url_env] = profile.url(svc)
    bank = extra.get("HW_BANK_URL")
    if bank:
        extra["HW_BANK_A_URL"] = bank  # второе имя того же адреса
        extra["AGENT_BANK_URL"] = bank  # так его читают настройки помощника
    if stub:
        extra["AGENT_LLM_PROVIDER"] = "stub"
    return hw.base_env(extra)


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Запуск всего проекта одной командой")
    parser.add_argument("--role", help="запустить на портах роли (по умолчанию — порты человека или HW_PORT_BASE)")
    parser.add_argument("--check", action="store_true", help="поднять, проверить, погасить; итог DEV=OK|FAIL")
    parser.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    parser.add_argument("--stub", action="store_true", help="модель-заглушка, даже если ключ есть")
    parser.add_argument("--release", action="store_true", help="интерфейс из готовой сборки apps/web/dist")
    parser.add_argument("--only", help="только эти сервисы через запятую: mockbank,agent,web")
    args = parser.parse_args(argv)

    try:
        profile = hw.current_profile(args.role)
    except ValueError as exc:
        print(exc)
        return 2
    python, has_venv = hw.tools_python()
    who = "человек" if profile.is_human else f"роль {profile.name}"
    print(f"== Запуск проекта: {who}, порты от {profile.port_base}, интерфейс на {profile.web_port} ==")
    if not has_venv:
        print("Нет папки .venv с зависимостями Python. Её создаёт установка — см. docs/09-deploy.md.")
        print("DEV=FAIL" if args.check else "")
        return 1

    wanted = {x.strip() for x in args.only.split(",")} if args.only else None
    units: list[Unit] = []
    missing: list[Missing] = []
    candidates: list[tuple[str, Unit | Missing]] = [
        (svc.name, python_unit(svc, profile, python)) for svc in hw.SERVICES
    ]
    candidates.append(("web", web_unit(profile, python, args.release)))
    for name, item in candidates:
        if wanted is not None and name not in wanted:
            continue
        (units if isinstance(item, Unit) else missing).append(item)  # type: ignore[arg-type]

    for item in missing:
        print(f"  пропуск: {item.title} — {item.why}")
    if not units:
        print("Запускать пока нечего: ни один сервис ещё не написан.")
        print("DEV=FAIL" if args.check else "")
        return 3

    busy = busy_ports(units)
    if busy:
        print_busy(busy, profile)
        print("DEV=FAIL" if args.check else "")
        return 2

    env = service_env(profile, stub=args.stub or args.check)
    try:
        for unit in units:
            start(unit, env, profile.logs_dir)
        print(f"Запускаю: {', '.join(u.title for u in units)}. Жду, пока ответят…", flush=True)
        failed = wait_ready(units)
        if failed:
            for unit, why in failed:
                print(f"Ошибка: {unit.title} {why}. Журнал: {hw.rel(unit.log_path) if unit.log_path else '—'}")
                tail_text = log_tail(unit)
                if tail_text:
                    for line in tail_text.splitlines():
                        print(f"    {line}")
            print("DEV=FAIL" if args.check else "Останавливаю всё.")
            return 1

        front = next((u for u in units if u.name == "web"), None)
        address = front.public_url if front else units[0].public_url
        if args.check:
            problems = probe(units)
            for p in problems:
                print(f"Ошибка: {p}")
            print(f"Проверено: {len(units)} сервисов, пропущено: {len(missing)}")
            print("DEV=OK" if not problems else "DEV=FAIL")
            return 0 if not problems else 1

        print()
        print(f"Готово. Откройте в браузере: {address}")
        print(f"Журналы: {hw.rel(profile.logs_dir)}/")
        print("Остановить: закройте это окно или нажмите Ctrl+C.")
        if not args.no_browser and profile.is_human and front is not None:
            with contextlib.suppress(Exception):
                webbrowser.open(address)
        while True:
            time.sleep(1)
            for unit in units:
                if unit.proc is not None and unit.proc.poll() is not None:
                    print(f"\n{unit.title} остановился (код {unit.proc.returncode}). Последние строки журнала:")
                    print(log_tail(unit))
                    print("Остановите всё (Ctrl+C) и запустите заново.")
                    unit.proc = None
    except KeyboardInterrupt:
        print("\nОстанавливаю…")
        return 0
    finally:
        stop_all(units)


if __name__ == "__main__":
    sys.exit(main())

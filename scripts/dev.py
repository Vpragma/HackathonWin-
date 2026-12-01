"""Запуск всего проекта одной командой: банк, помощник, реестры и интерфейс — один адрес в браузере.

    py scripts/dev.py                  # человек: порты 8100–8103 и 5173, браузер откроется сам
    py scripts/dev.py --role dev-web   # роль: порты от её базы (8230…, интерфейс 8235)
    py scripts/dev.py --check          # поднять, убедиться, что всё отвечает, погасить; итог DEV=OK|FAIL
    py scripts/dev.py --stub           # модель-заглушка, даже если ключ есть
    py scripts/dev.py --stand          # стенд для жюри: вход по QR в бот, табло — http://localhost:5173/stand
    py scripts/dev.py --bot            # опрашивать бота здесь (пока сайт на сервере, бота опрашивает он)
    py scripts/dev.py --release        # интерфейс — сборка для показа (scripts/serve.py); у человека по умолчанию
    py scripts/dev.py --dev            # интерфейс — сервер разработки Vite; у ролей по умолчанию

Повторный запуск, пока работает первый, ничего не запускает: показывает адрес и открывает браузер.
Первый запуск (данных банка ещё нет) сам сбрасывает демо-данные к исходным; --reset — сбросить и в другой раз.
Каждый запуск получает свой случайный служебный ключ банка (Р-37); у человека профиль demo, с --public — public.
Сборка для показа пересобирается сама, если исходники интерфейса или texts/ новее неё.

Чего ещё нет в проекте, скрипт пропускает с пометкой. Занятый порт — понятное сообщение и выход без запуска.
Журналы сервисов — logs/<профиль>/<сервис>.log. Остановить — Ctrl+C или закрыть окно.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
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
import reset_demo  # noqa: E402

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
def find_entry(app_dir: Path) -> tuple[str, str, str, bool] | None:
    """(модуль, каталог для --app-dir или "", объект, это фабрика?) для uvicorn или None, если сервиса нет.

    По контракту (apps/common/CONTRACTS.md, раздел 2): main.py с `app = create_app()`. Годится и одна фабрика.
    """
    for module, sys_dir, path in hw.module_candidates(app_dir, ENTRY_FILES):
        text = path.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^app\s*(:[^=\n]+)?=", text, re.MULTILINE):
            return module, sys_dir, "app", False
        if re.search(r"^def create_app\(", text, re.MULTILINE):
            return module, sys_dir, "create_app", True
    return None


def python_unit(svc: hw.Service, profile: hw.Profile, python: str) -> Unit | Missing:
    app_dir = hw.resolve_app_dir(svc.app_dir)
    if app_dir is None:
        return Missing(svc.title, f"ещё не написан ({svc.app_dir})")
    entry = find_entry(app_dir)
    if entry is None:
        return Missing(svc.title, f"нет {hw.rel(app_dir)}/main.py с объектом app")
    module, sys_dir, attr, factory = entry
    port = profile.port(svc)
    args = [python, "-m", "uvicorn"]
    if sys_dir:
        args += ["--app-dir", sys_dir]
    args.append(f"{module}:{attr}")
    if factory:
        args.append("--factory")
    args += ["--host", "127.0.0.1", "--port", str(port), "--no-access-log", "--timeout-keep-alive", "75"]
    url = profile.url(svc)
    return Unit(svc.name, svc.title, port, url, url, args)


# Что входит в сборку интерфейса: если что-то из этого новее сборки — пересобираем перед показом.
WEB_SOURCES = (
    "apps/web/src",
    "apps/web/public",
    "apps/web/index.html",
    "apps/web/package.json",
    "apps/web/vite.config.ts",
    "apps/web/tsconfig.json",
    "texts",
)


def newest_mtime(paths: list[Path]) -> float:
    newest = 0.0
    for base in paths:
        if base.is_file():
            newest = max(newest, base.stat().st_mtime)
        elif base.is_dir():
            for f in base.rglob("*"):
                if f.is_file() and "node_modules" not in f.parts:
                    newest = max(newest, f.stat().st_mtime)
    return newest


def build_is_stale() -> bool:
    index = ROOT / hw.WEB_DIR / "dist" / "index.html"
    if not index.is_file():
        return True
    return newest_mtime([ROOT / p for p in WEB_SOURCES]) > index.stat().st_mtime


def ensure_build(env: dict[str, str], force: bool = False) -> tuple[bool, str]:
    """Собрать интерфейс, если сборки нет или она старее исходников. (есть ли что показывать, пояснение)."""
    web = ROOT / hw.WEB_DIR
    dist = web / "dist" / "index.html"
    npm = shutil.which("npm")
    if npm is None or not (web / "node_modules").is_dir():
        if dist.is_file():
            return True, "показываю готовую сборку (пересобрать нечем: нет npm install в apps/web)"
        return False, "интерфейс не собран и собрать нечем: выполните py scripts/setup.py"
    if not force and not build_is_stale():
        return True, "сборка свежая"
    print("Собираю интерфейс (до минуты)…", flush=True)
    res = hw.run_capture([npm, "run", "build"], cwd=web, env=env, timeout=600)
    if res.code == 0:
        return True, "интерфейс собран"
    print("Сборка интерфейса не прошла:")
    for line in hw.tail(res.output, 25).splitlines():
        print(f"    {line}")
    if dist.is_file():
        return True, "сборка не прошла — показываю прошлую сборку"
    return False, "сборка не прошла, а прошлой сборки нет"


def web_unit(profile: hw.Profile, python: str, mode: str) -> Unit | Missing:
    """Интерфейс: mode="release" — сборка через scripts/serve.py, mode="dev" — сервер разработки Vite."""
    web = ROOT / hw.WEB_DIR
    title = "Интерфейс"
    port = profile.web_port
    url = f"http://127.0.0.1:{port}"
    if not (web / "package.json").is_file():
        return Missing(title, f"ещё не написан ({hw.WEB_DIR})")
    has_modules = (web / "node_modules").is_dir()
    if mode == "release":
        if not has_modules and not (web / "dist" / "index.html").is_file():
            return Missing(title, "не собран и собрать нечем: выполните py scripts/setup.py")
        args = [python, str(ROOT / "scripts" / "serve.py"), "--port", str(port)]
        return Unit("web", title, port, url, profile.web_url, args, health_path="/_serve/health")
    if not has_modules:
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
    title += " (разработка)"
    return Unit("web", title, port, url, profile.web_url, args, cwd=web, ready_s=WEB_READY_S, health_path="/")


def stop_on_signal() -> dict[int, object]:
    """SIGTERM (systemd, `kill`) и Ctrl+Break гасят всё так же аккуратно, как Ctrl+C: без брошенных процессов.

    Возвращает прежние обработчики, чтобы вернуть их после остановки.
    """

    def handler(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    previous: dict[int, object] = {}
    for name in ("SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            with contextlib.suppress(ValueError, OSError):  # не из главного потока — оставляем как есть
                previous[sig] = signal.signal(sig, handler)
    return previous


def restore_signals(previous: dict[int, object]) -> None:
    for sig, old in previous.items():
        with contextlib.suppress(ValueError, OSError, TypeError):
            signal.signal(sig, old)  # type: ignore[arg-type]


# --- Данные -----------------------------------------------------------------------------------------
def prepare_data(profile: hw.Profile, force: bool = False) -> bool:
    """Первый запуск (данных банка ещё нет) или --reset — сбросить демо-данные к исходным.

    Возвращает, был ли сброс. Сервисы в этот момент ещё не запущены, поэтому сброс идёт модулями reset.py.
    """
    first_run = not (profile.data_dir / "mockbank").exists()
    if not (force or first_run):
        return False
    print("Первый запуск: готовлю демо-данные…" if first_run else "Сбрасываю демо-данные…", flush=True)
    _, failed = reset_demo.run_reset(profile)
    if failed:
        print("Сброс прошёл не до конца — см. строки выше. Запускаю с тем, что есть.")
    return True


# --- Уже запущен? -----------------------------------------------------------------------------------
def state_path(profile: hw.Profile) -> Path:
    return profile.logs_dir / "running.json"


def read_running(profile: hw.Profile) -> dict | None:
    """Сведения о работающем запуске этого профиля или None, если его нет."""
    try:
        state = json.loads(state_path(profile).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or not hw.pid_alive(int(state.get("pid") or 0)):
        return None
    return state


def write_running(profile: hw.Profile, address: str, units: list[Unit]) -> None:
    state = {"pid": os.getpid(), "address": address, "ports": [u.port for u in units]}
    profile.logs_dir.mkdir(parents=True, exist_ok=True)
    state_path(profile).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def clear_running(profile: hw.Profile) -> None:
    path = state_path(profile)
    with contextlib.suppress(OSError, ValueError, AttributeError):
        if json.loads(path.read_text(encoding="utf-8")).get("pid") == os.getpid():
            path.unlink()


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


def service_env(profile: hw.Profile, stub: bool, console: bool = True, llm_mode: str = "live") -> dict[str, str]:
    """Окружение сервисов запуска.

    Служебный ключ банка (Р-37) — случайный на каждый запуск, если человек не задал свой в окружении.
    Он уходит только дочерним процессам (банк, прокси) и нигде не печатается и не пишется в файлы.
    console — пульт сбоев: прокси пускает /bank/api/_service/* и подставляет ключ (HW_DEMO_CONSOLE=1).
    """
    data = profile.data_dir
    extra = {
        "HW_PORT_BASE": str(profile.port_base),
        "HW_PROFILE": profile.name,
        "HW_DATA_DIR": str(data),
        "HW_WEB_URL": profile.web_url,
        "AGENT_DATA_DIR": str(data / "agent"),
        "HW_BANK_SERVICE_KEY": os.environ.get("HW_BANK_SERVICE_KEY", "").strip() or secrets.token_urlsafe(24),
        "HW_DEMO_CONSOLE": "1" if console else "0",
    }
    for svc in hw.SERVICES:
        extra[svc.url_env] = profile.url(svc)
    bank = extra.get("HW_BANK_URL")
    if bank:
        extra["HW_BANK_A_URL"] = bank  # второе имя того же адреса
        extra["AGENT_BANK_URL"] = bank  # так его читают настройки помощника
    if stub:
        extra["AGENT_LLM_PROVIDER"] = "stub"
    if not os.environ.get("HW_TZ_CLOUD_MODEL", "").strip():
        # банк из ТЗ: модель разрешили организаторы (слово человека 01.12, 15:15); в неё уходят метки вместо имён,
        # УНП и счетов. Закрыть контур — задать HW_TZ_CLOUD_MODEL=0 в окружении до запуска
        extra["HW_TZ_CLOUD_MODEL"] = "1"
    if llm_mode in ("record", "replay"):
        extra["AGENT_LLM_MODE"] = llm_mode  # docs/14, раздел 2: запись ответов модели или показ по записи без сети
    return hw.base_env(extra)


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Запуск всего проекта одной командой")
    parser.add_argument("--role", help="запустить на портах роли (по умолчанию — порты человека или HW_PORT_BASE)")
    parser.add_argument("--check", action="store_true", help="поднять, проверить, погасить; итог DEV=OK|FAIL")
    parser.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    parser.add_argument("--stub", action="store_true", help="модель-заглушка, даже если ключ есть")
    parser.add_argument("--stand", action="store_true", help="стенд для жюри (docs/15, раздел 1): вход по QR в бот")
    parser.add_argument("--bot", action="store_true", help="опрашивать бота Telegram здесь, а не на сервере сайта")
    parser.add_argument(
        "--public",
        action="store_true",
        help="режим «попробуйте сами»: профиль public, без пульта сбоев — /bank/api/_service/* закрыт (404)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--release", action="store_true", help="интерфейс — сборка для показа (у человека по умолчанию)")
    mode.add_argument("--dev", action="store_true", help="интерфейс — сервер разработки Vite (у ролей по умолчанию)")
    parser.add_argument("--only", help="только эти сервисы через запятую: mockbank,agent,web")
    parser.add_argument("--reset", action="store_true", help="перед запуском сбросить демо-данные к исходным")
    replay = parser.add_mutually_exclusive_group()
    replay.add_argument("--record", action="store_true", help="настоящая модель, каждый её ответ — в demo/replay/")
    replay.add_argument("--replay", action="store_true", help="показ без модели и сети: ответы — из demo/replay/")
    args = parser.parse_args(argv)

    def fail(code: int) -> int:
        if args.check:
            print("DEV=FAIL")
        return code

    try:
        profile = hw.current_profile(args.role)
    except ValueError as exc:
        print(exc)
        return fail(2)
    python, has_venv = hw.tools_python()
    web_mode = "release" if args.release else "dev" if args.dev else ("release" if profile.is_human else "dev")
    who = "человек" if profile.is_human else f"роль {profile.name}"
    print(f"== Запуск проекта: {who}, порты от {profile.port_base}, интерфейс на {profile.web_port} ==")

    running = None if args.check else read_running(profile)
    if running:
        address = running.get("address") or profile.web_url
        print(f"Проект уже запущен в другом окне. Адрес: {address}")
        print("Второй раз не запускаю. Чтобы перезапустить — закройте то окно и запустите снова.")
        if not args.no_browser and profile.is_human:
            with contextlib.suppress(Exception):
                webbrowser.open(address)
        return 0

    if not has_venv:
        print("Нет папки .venv с зависимостями Python. Выполните один раз: py scripts/setup.py (docs/09-deploy.md).")
        return fail(1)

    wanted = {x.strip() for x in args.only.split(",")} if args.only else None
    units: list[Unit] = []
    missing: list[Missing] = []
    candidates: list[tuple[str, Unit | Missing]] = [
        (svc.name, python_unit(svc, profile, python)) for svc in hw.SERVICES
    ]
    candidates.append(("web", web_unit(profile, python, web_mode)))
    for name, item in candidates:
        if wanted is not None and name not in wanted:
            continue
        (units if isinstance(item, Unit) else missing).append(item)  # type: ignore[arg-type]

    for item in missing:
        print(f"  пропуск: {item.title} — {item.why}")
    if not units:
        print("Запускать пока нечего: ни один сервис ещё не написан.")
        return fail(3)

    busy = busy_ports(units)
    if busy:
        print_busy(busy, profile)
        return fail(2)

    llm_mode = "record" if args.record else "replay" if args.replay else "live"
    env = service_env(profile, stub=args.stub or args.check, console=not args.public, llm_mode=llm_mode)
    if args.public:
        env["HW_PROFILE"] = "public"  # Р-42: режим «попробуйте сами» — профиль public
    if args.stand:
        env["HW_STAND"] = "1"  # стенд включается только явно; без него бот — только для привязанных чатов
    if args.stand or args.bot:
        env["HW_TELEGRAM_BOT"] = "1"  # дома бот выключен, пока человек не включит: опрашивает его одно место
    if not args.check:
        prepare_data(profile, force=args.reset)
    front = next((u for u in units if u.name == "web"), None)
    if front is not None and web_mode == "release":
        ok, note = ensure_build(env)
        print(f"  интерфейс: {note}")
        if not ok:
            units.remove(front)
            front = None
            if not units:
                return fail(1)

    wrote_state = False
    previous_signals = stop_on_signal()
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
            if not args.check:
                print("Останавливаю всё.")
            return fail(1)

        address = front.public_url if front else units[0].public_url
        if args.check:
            problems = probe(units)
            for p in problems:
                print(f"Ошибка: {p}")
            print(f"Проверено: {len(units)} сервисов, пропущено: {len(missing)}")
            print("DEV=OK" if not problems else "DEV=FAIL")
            return 0 if not problems else 1

        write_running(profile, address, units)
        wrote_state = True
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
        if wrote_state:
            clear_running(profile)
        restore_signals(previous_signals)


if __name__ == "__main__":
    sys.exit(main())

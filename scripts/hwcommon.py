"""Общие помощники служебных скриптов: пути, Python из .venv, порты, сервисы, процессы.

Только стандартная библиотека: модуль работает и на системном Python, и в `.venv`,
из Git Bash и из PowerShell, при русских буквах в пути.
"""

from __future__ import annotations

import contextlib
import os
import signal
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IS_WIN = os.name == "nt"

# --- Порты ------------------------------------------------------------------------------------------
# Человек (start.bat): 8100–8103 и 5173. Роли — от своей базы (CLAUDE.md, раздел «Зоны»).
HUMAN_PORT_BASE = 8100
HUMAN_WEB_PORT = 5173
WEB_OFFSET = 5  # у ролей интерфейс живёт на базе + 5: 8235 у dev-web, 8265 у devops

ROLE_PORT_BASES: dict[str, int] = {
    "lead": 8200,
    "dev-agent": 8210,
    "dev-bank": 8220,
    "dev-web": 8230,
    "tester": 8240,
    "security-tester": 8250,
    "devops": 8260,
    "designer": 8270,
}


@dataclass(frozen=True)
class Service:
    """Сервис на Python (FastAPI), который поднимает dev.py."""

    name: str  # имя для людей и для файлов журнала
    app_dir: str  # каталог приложения от корня проекта
    offset: int  # порт = база + offset
    title: str  # как назвать в сообщениях
    url_env: str  # в какой переменной окружения остальные узнают его адрес


# Раскладка как в настройках помощника (apps/agent/settings.py): банк — база, помощник — база + 1.
SERVICES: tuple[Service, ...] = (
    Service("mockbank", "apps/mockbank", 0, "Банк А", "HW_BANK_URL"),
    Service("agent", "apps/agent", 1, "Помощник", "HW_AGENT_URL"),
    Service("mockbank-b", "apps/mockbank-b", 2, "Банк Б", "HW_BANK_B_URL"),
    Service("registry", "apps/registry", 3, "Реестры", "HW_REGISTRY_URL"),
    Service("mockbank-tz", "apps/mockbank-tz", 4, "Банк из ТЗ", "HW_BANK_TZ_URL"),
)

WEB_DIR = "apps/web"


@dataclass(frozen=True)
class Profile:
    """Чей это запуск: человека (порты 8100–8103 и 5173) или роли (порты от её базы)."""

    name: str  # "demo" для человека, иначе имя роли или "base<число>"
    port_base: int
    web_port: int

    @property
    def is_human(self) -> bool:
        return self.port_base == HUMAN_PORT_BASE

    @property
    def data_dir(self) -> Path:
        return ROOT / "data" / self.name

    @property
    def logs_dir(self) -> Path:
        return ROOT / "logs" / self.name

    def port(self, service: Service) -> int:
        return self.port_base + service.offset

    def url(self, service: Service) -> str:
        return f"http://127.0.0.1:{self.port(service)}"

    @property
    def web_url(self) -> str:
        return f"http://localhost:{self.web_port}"


def profile_for_base(base: int) -> Profile:
    if base == HUMAN_PORT_BASE:
        return Profile("demo", base, HUMAN_WEB_PORT)
    for role, role_base in ROLE_PORT_BASES.items():
        if role_base == base:
            return Profile(role, base, base + WEB_OFFSET)
    return Profile(f"base{base}", base, base + WEB_OFFSET)


def current_profile(role: str | None = None, env: dict[str, str] | None = None) -> Profile:
    """Профиль запуска: явная роль → её база; иначе HW_PORT_BASE; иначе порты человека."""
    if role:
        if role in ("human", "demo"):
            return profile_for_base(HUMAN_PORT_BASE)
        if role not in ROLE_PORT_BASES:
            raise ValueError(f"Неизвестная роль «{role}». Есть: {', '.join(ROLE_PORT_BASES)}, human")
        return profile_for_base(ROLE_PORT_BASES[role])
    source = os.environ if env is None else env
    raw = (source.get("HW_PORT_BASE") or "").strip()
    if raw:
        try:
            base = int(raw)
        except ValueError as exc:
            raise ValueError(f"HW_PORT_BASE должен быть числом, а не «{raw}»") from exc
        return profile_for_base(base)
    return profile_for_base(HUMAN_PORT_BASE)


# --- Консоль и окружение ----------------------------------------------------------------------------
def setup_console() -> None:
    """Вывод в UTF-8 без падений на символах, которых нет в кодовой странице консоли."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(encoding="utf-8", errors="replace")


def venv_python() -> Path | None:
    candidate = ROOT / ".venv" / ("Scripts/python.exe" if IS_WIN else "bin/python")
    return candidate if candidate.exists() else None


def tools_python() -> tuple[str, bool]:
    """Python для проверок и сервисов: из .venv, если он есть. Второе значение — найден ли .venv."""
    venv = venv_python()
    if venv is not None:
        return str(venv), True
    return sys.executable, False


def cache_dir(*parts: str) -> Path:
    path = ROOT.joinpath(".cache", *parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def base_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Окружение дочерних процессов: UTF-8, корень проекта в путях, кэши и временные файлы в проекте."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    old_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + old_path if old_path else "")
    tmp = str(cache_dir("tmp"))
    env["TMP"] = tmp
    env["TEMP"] = tmp
    env.setdefault("PIP_CACHE_DIR", str(cache_dir("pip")))
    env.setdefault("npm_config_cache", str(cache_dir("npm")))
    env["PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD"] = "1"
    env.setdefault("NO_COLOR", "1")
    env.setdefault("FORCE_COLOR", "0")
    if extra:
        env.update(extra)
    return env


def resolve_app_dir(app_dir: str) -> Path | None:
    """Каталог сервиса; имя с подчёркиванием вместо дефиса тоже годится (apps/mockbank_b)."""
    for candidate in (ROOT / app_dir, ROOT / app_dir.replace("-", "_")):
        if candidate.is_dir():
            return candidate
    return None


def module_candidates(app_dir: Path, filenames: tuple[str, ...]) -> list[tuple[str, str, Path]]:
    """Где может лежать модуль сервиса и как его импортировать: (имя модуля, каталог для sys.path или "", файл).

    apps/mockbank/main.py        → ("apps.mockbank.main", "", …)            — каталог-пакет
    apps/mockbank-b/mockbank_b/  → ("mockbank_b.main", "apps/mockbank-b", …) — пакет внутри каталога с дефисом
    любой/каталог/main.py        → ("main", "любой/каталог", …)
    """
    is_package = (app_dir / "__init__.py").is_file() and app_dir.name.isidentifier() and app_dir.parent == ROOT / "apps"
    bases: list[tuple[Path, str]] = [(app_dir, "")]
    if app_dir.is_dir():
        for sub in sorted(app_dir.iterdir()):
            if sub.is_dir() and sub.name.isidentifier() and sub.name != "tests" and (sub / "__init__.py").is_file():
                bases.append((sub, sub.name + "."))
    found: list[tuple[str, str, Path]] = []
    for base, prefix in bases:
        for fname in filenames:
            path = base / fname
            if not path.is_file():
                continue
            name = prefix + path.stem
            if is_package:
                found.append((f"apps.{app_dir.name}.{name}", "", path))
            else:
                found.append((name, str(app_dir), path))
    return found


def rel(path: Path) -> str:
    """Путь от корня проекта с прямыми слэшами — для сообщений."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(path).as_posix()


# --- Порты и процессы -------------------------------------------------------------------------------
def port_busy(port: int, host: str = "127.0.0.1") -> bool:
    """Порт занят, если на нём кто-то слушает или его нельзя занять."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        if sock.connect_ex((host, port)) == 0:
            return True
    # Обычный bind — как у uvicorn и Vite. Исключительный (SO_EXCLUSIVEADDRUSE) на Windows считал бы занятым порт,
    # на котором остались закрытые соединения в TIME_WAIT, и человек видел бы «порт занят» сразу после перезапуска.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return True
    return False


def pid_alive(pid: int) -> bool:
    """Жив ли процесс. На Windows — через OpenProcess: os.kill(pid, 0) там не проверка, а остановка."""
    if pid <= 0:
        return False
    if IS_WIN:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def group_kwargs() -> dict[str, object]:
    """Дочерний процесс — в своей группе: так его можно погасить вместе со всеми потомками."""
    if IS_WIN:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def kill_tree(proc: subprocess.Popen) -> None:
    """Погасить процесс со всеми потомками (npm → node → vite, uvicorn → рабочие процессы)."""
    if proc.poll() is not None:
        return
    if IS_WIN:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=10)


@dataclass
class RunResult:
    code: int
    output: str
    timed_out: bool = False


def run_capture(
    args: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float = 600,
) -> RunResult:
    """Запустить команду без ввода, собрать вывод, по тайм-ауту погасить всё дерево процессов."""
    try:
        proc = subprocess.Popen(
            args,
            cwd=str(cwd or ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            **group_kwargs(),
        )
    except OSError as exc:
        return RunResult(127, f"Не удалось запустить {args[0]}: {exc}")
    try:
        out, _ = proc.communicate(timeout=timeout)
        return RunResult(proc.returncode, out.decode("utf-8", errors="replace"))
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        try:
            out, _ = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            out = b""
        text = out.decode("utf-8", errors="replace") if out else ""
        return RunResult(124, text + f"\n… остановлено по тайм-ауту {int(timeout)} с", timed_out=True)


def tail(text: str, lines: int) -> str:
    parts = text.rstrip().splitlines()
    if len(parts) <= lines:
        return "\n".join(parts)
    return "\n".join([f"… (ещё {len(parts) - lines} строк выше)", *parts[-lines:]])

"""Выкладка сайта на сервер одной командой (docs/21, раздел 1.5).

    py scripts/deploy.py              # проверка → сборка → выкладка → проверка снаружи
    py scripts/deploy.py --dry-run    # всё, кроме самой выкладки: собрать и проверить, что уйдёт на сервер
    py scripts/deploy.py --check      # только проверка снаружи (адрес — в deploy/site.json)

На сервер уходит только то, что перечислено здесь: код сервисов, тексты и готовая сборка экрана. Файла `.env`, данных,
журналов, снимков и рабочих записей в выгрузке нет; перед отправкой она проверяется поиском по виду ключей и токенов, и
так же проверяется вывод сборки. Секреты человек вписывает на сервере сам; этот скрипт их не видит и не меняет.
Код никуда не публикуется: папка загружается программой хостинга в закрытый проект.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
STAGE = ROOT / ".cache" / "deploy"
SITE = ROOT / "deploy" / "site.json"
WEB = ROOT / "apps" / "web"
MIN_PAUSE_S = 0  # паузы нет — слово человека 02.12 16:50 «убери паузу» (было 20 мин: выкладка кратко прерывает гостей)

# Что уходит на сервер: (откуда, какие файлы). Всего остального там нет.
PARTS: tuple[tuple[str, str], ...] = (
    ("apps/agent", "**/*"),
    ("apps/common", "**/*"),
    ("apps/mockbank", "**/*.py"),
    ("apps/mockbank_b", "**/*.py"),
    ("apps/mockbank_tz", "**/*.py"),
    ("work/tz/data", "*.json"),
    ("work/tz/data-v2", "*.json"),
    ("apps/registry", "**/*.py"),
    ("apps/telegram", "**/*.py"),
    ("apps/site", "**/*.py"),
    ("evals", "**/*"),
    ("demo/invoices", "**/*"),
    ("texts", "*"),
)
FILES = ("apps/__init__.py", "scripts/serve.py", "conftest.py", "pyproject.toml")
SUFFIXES = {".py", ".json", ".yaml", ".yml", ".txt", ".xsd", ".ttf", ".otf", ".woff2", ".md", ".pdf", ".png", ".jpg",
            ".jpeg", ".csv", ".svg", ".toml", ".html", ".pem"}  # fmt: skip
SKIP_DIRS = {"__pycache__", ".cache", "node_modules", "tests", "dist", "data", "logs"}
SKIP_NAMES = {".env"}
BIG = 3 * 1024 * 1024  # файл больше трёх мегабайт на сервере не нужен

# Как выглядят секреты. Совпало — выкладки не будет.
SECRETS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ключ модели", re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}")),
    ("токен бота", re.compile(r"(?<![0-9])\d{8,10}:AA[A-Za-z0-9_-]{30,}")),
    ("пароль", re.compile(r"HW_PASSWORD_[A-Z]+\s*=\s*[^\s\"'`]{8,}")),
    ("ключ GigaChat", re.compile(r"AGENT_GIGACHAT_AUTH_KEY\s*=\s*[A-Za-z0-9+/=]{20,}")),
)
GZIP_SUFFIXES = {".js", ".css", ".svg", ".html", ".json", ".txt"}


def site() -> dict:
    return json.loads(SITE.read_text(encoding="utf-8"))


def wanted() -> dict[str, Path]:
    """Что лежит на сервере: путь там → файл здесь."""
    out: dict[str, Path] = {}
    for base, mask in PARTS:
        for f in sorted((ROOT / base).glob(mask)):
            rel = f.relative_to(ROOT)
            if not f.is_file() or f.name in SKIP_NAMES or f.name.startswith(".env"):
                continue
            # тесты сервисов на сервере не нужны; набор атак — нужен: его запускает экзамен в пульте
            # каталоги-исключения ищем ниже названной части: «work/tz/data» названа целиком — это данные банка из ТЗ
            inner = f.relative_to(ROOT / base).parts[:-1]
            if set(inner) & SKIP_DIRS or f.suffix.lower() not in SUFFIXES or f.stat().st_size > BIG:
                continue
            out[rel.as_posix()] = f
    for name in FILES:
        out[name] = ROOT / name
    dist = WEB / "dist"
    for f in sorted(dist.rglob("*")):
        if f.is_file() and f.suffix != ".map":
            out[(Path("apps/web/dist") / f.relative_to(dist)).as_posix()] = f
    out["Dockerfile"] = ROOT / "deploy" / "Dockerfile"
    out["requirements.txt"] = ROOT / "requirements.txt"
    return out


def write_stage(stage: Path = STAGE) -> list[Path]:
    """Собрать выгрузку в отдельной папке; лишнее, что положила прошлая выкладка, убрать."""
    stage.mkdir(parents=True, exist_ok=True)
    files = wanted()
    keep: set[Path] = set()
    for rel, src in files.items():
        dst = stage / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        if not dst.is_file() or dst.read_bytes() != data:
            dst.write_bytes(data)
        keep.add(dst)
        if rel.startswith("apps/web/dist/") and src.suffix in GZIP_SUFFIXES and len(data) > 1024:
            packed = dst.with_name(dst.name + ".gz")
            packed.write_bytes(gzip.compress(data, 9, mtime=0))
            keep.add(packed)
    for old in sorted(p for p in stage.rglob("*") if p.is_file() and p not in keep):
        old.unlink()
    return sorted(keep)


def find_secrets(files: list[Path]) -> list[str]:
    found = []
    for f in files:
        if f.suffix == ".gz":
            continue
        text = f.read_bytes().decode("utf-8", errors="ignore")
        for name, pattern in SECRETS:
            if pattern.search(text):
                found.append(f"{name}: {f.relative_to(STAGE).as_posix() if f.is_relative_to(STAGE) else f}")
    return found


def secrets_in_text(text: str) -> list[str]:
    return [name for name, pattern in SECRETS if pattern.search(text)]


def railway(*args: str, timeout: float = 120, cwd: Path = STAGE) -> tuple[int, str]:
    """Программа хостинга. Вывод не печатается целиком: в нём может быть имя учётной записи."""
    exe = shutil.which("railway.cmd") or shutil.which("railway")
    if exe is None:
        return 127, "программа railway не найдена"
    cmd = ["cmd", "/c", "railway", *args] if os.name == "nt" else [exe, *args]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                         cwd=str(cwd), stdin=subprocess.DEVNULL)  # fmt: skip
    return res.returncode, res.stdout + res.stderr


def target() -> list[str]:
    s = site()
    return ["-p", s["project"], "-e", s["environment"], "-s", s["service"]]


def latest() -> tuple[str, str]:
    """(номер, состояние) последней выкладки."""
    code, out = railway("deployment", "list", *target(), "--json")
    try:
        items = json.loads(out[out.index("[") :]) if code == 0 else []
        return str(items[0].get("id", "")), str(items[0].get("status", "?"))
    except (ValueError, IndexError, AttributeError):
        return "", "?"


def upload(message: str) -> str | None:
    """Загрузить выгрузку. Сборку не ждём здесь: программа хостинга умеет зависнуть на неудачной выкладке."""
    before, _ = latest()
    flags = ("--detach", "--no-gitignore", "--path-as-root", "-m", message)
    code, out = railway("up", *target(), *flags, ".", timeout=600)
    if secrets_in_text(out):
        print("В выводе загрузки похоже на секрет — остановлено.")
        return None
    if code != 0:
        print(hw.tail(out, 15))
        return None
    for _ in range(24):
        new, _status = latest()
        if new and new != before:
            return new
        time.sleep(5)
    return None


def wait_live(deployment: str, timeout_s: float = 900) -> str:
    """Ждём, пока новая версия заработает: SUCCESS, FAILED или CRASHED. Журнал сборки проверяем на секреты."""
    deadline = time.monotonic() + timeout_s
    status = "?"
    shown = ""
    while time.monotonic() < deadline:
        found, status = latest()
        if found == deployment and status != shown:
            shown = status
            print(f"  {status}", flush=True)
        if found == deployment and status in ("SUCCESS", "FAILED", "CRASHED", "REMOVED"):
            break
        time.sleep(6)
    _, out = railway("logs", *target(), "--build", deployment, "--lines", "400")
    (ROOT / ".cache" / "deploy-build.log").write_text(out, encoding="utf-8")
    leaked = secrets_in_text(out)
    if leaked:
        print("В журнале сборки похоже на секрет:", ", ".join(leaked))
        return "LEAK"
    if status != "SUCCESS":
        print(hw.tail(out, 20))
    return status


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Выкладка сайта на сервер")
    parser.add_argument("--dry-run", action="store_true", help="собрать и проверить, но не выкладывать")
    parser.add_argument("--check", action="store_true", help="только проверка снаружи")
    parser.add_argument("--force", action="store_true", help="выложить, даже если прошлая выкладка была только что")
    parser.add_argument("--message", default="", help="подпись выкладки")
    parser.add_argument("--fast", action="store_true",
                        help="быстро («выложи» — не дольше 3 минут, слово человека 02.12): без проверки выгрузки "
                             "здесь и снаружи; сборка экрана и поиск секретов остаются")  # fmt: skip
    args = parser.parse_args(argv)
    import site_check

    address = site()["address"]
    if args.check:
        return site_check.main([address])

    state = ROOT / ".cache" / "deploy-last.txt"
    if not args.dry_run and not args.force and state.is_file() and time.time() - state.stat().st_mtime < MIN_PAUSE_S:
        print("Прошлая выкладка была меньше двадцати минут назад. Подождите или добавьте --force.")
        return 2

    print("1. Сборка экрана…", flush=True)
    npm = shutil.which("npm")
    env = {**os.environ, "npm_config_cache": str(ROOT / ".cache" / "npm"), "PYTHONUTF8": "1"}
    res = hw.run_capture([npm or "npm", "run", "build"], cwd=WEB, env=env, timeout=600)
    if res.code != 0:
        print(hw.tail(res.output, 25))
        print("Сборка экрана не прошла — сломанное не выкладываю.")
        return 1

    print("2. Выгрузка…", flush=True)
    files = write_stage()
    size = sum(f.stat().st_size for f in files)
    print(f"  файлов {len(files)}, {size / 1e6:.1f} МБ")
    found = find_secrets(files)
    if found:
        print("В выгрузке похоже на секрет — остановлено:")
        for line in found:
            print(f"  {line}")
        return 1
    print("  секретов в выгрузке нет")

    if args.fast:
        print("3. Проверка выгрузки здесь — пропущена (--fast)", flush=True)
    else:
        print("3. Проверка той же выгрузки здесь: один процесс, один порт…", flush=True)
        if site_check.run_local(STAGE) != 0:
            print("Сайт из выгрузки не прошёл проверку — сломанное не выкладываю.")
            return 1
    if args.dry_run:
        print("DEPLOY=DRY")
        return 0

    print("4. Выкладка…", flush=True)
    deployment = upload(args.message or time.strftime("%d.%m %H:%M"))
    if deployment is None:
        print("DEPLOY=FAIL")
        return 1
    status = wait_live(deployment)
    if status != "SUCCESS":
        code, out = railway("logs", *target(), "--lines", "40")
        if not secrets_in_text(out):
            print(hw.tail(out, 30))
        print("DEPLOY=FAIL")
        return 1
    state.write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
    if args.fast:
        print("DEPLOY=LIVE (проверка снаружи пропущена: py scripts/deploy.py --check)")
        return 0

    print("5. Проверка снаружи…", flush=True)
    code = site_check.main([address])
    print("DEPLOY=OK" if code == 0 else "DEPLOY=FAIL")
    return code


if __name__ == "__main__":
    sys.exit(main())

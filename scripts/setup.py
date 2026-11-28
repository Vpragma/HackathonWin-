"""Установка проекта на новый компьютер одной командой. Нужен интернет, 3–5 минут.

    py scripts/setup.py            # всё: .venv и пакеты Python, пакеты интерфейса, файл .env, сборка интерфейса
    py scripts/setup.py --check    # только посмотреть, чего не хватает; ничего не ставит
    py scripts/setup.py --no-build # без сборки интерфейса
    python3 scripts/setup.py --no-node  # на сервере: без Node.js, интерфейс приезжает собранным (pack.py)

Что нужно заранее: Python 3.12 (python.org, при установке отметить «Add python.exe to PATH»)
и Node.js LTS (nodejs.org). Работает из PowerShell, cmd и Git Bash, в том числе в папке с русскими буквами.
Файл .env создаётся копией .env.sample, только если его ещё нет; ключ в него человек вписывает сам.
Последняя строка — SETUP=OK или SETUP=FAIL.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT
MIN_PYTHON = (3, 12)
MIN_NODE = 22
WEB_DIRS = ("apps/web", "apps/admin")


class Steps:
    def __init__(self) -> None:
        self.failed = 0

    def ok(self, name: str, note: str = "") -> None:
        print(f"[ OK ] {name}" + (f" — {note}" if note else ""), flush=True)

    def skip(self, name: str, note: str) -> None:
        print(f"[SKIP] {name} — {note}", flush=True)

    def fail(self, name: str, note: str, output: str = "") -> None:
        self.failed += 1
        print(f"[FAIL] {name} — {note}", flush=True)
        for line in hw.tail(output, 25).splitlines() if output else []:
            print(f"       {line}")


def parse_version(text: str) -> tuple[int, ...]:
    """«v22.11.0» или «Python 3.12.10» → (22, 11, 0)."""
    found = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not found:
        return ()
    return tuple(int(x) for x in found.groups() if x is not None)


def node_version() -> tuple[int, ...]:
    node = shutil.which("node")
    if node is None:
        return ()
    res = subprocess.run([node, "--version"], capture_output=True, text=True, check=False, timeout=30)
    return parse_version(res.stdout)


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Установка проекта на новый компьютер")
    parser.add_argument("--check", action="store_true", help="только проверить, ничего не ставить")
    parser.add_argument("--no-build", action="store_true", help="не собирать интерфейс")
    parser.add_argument("--no-node", action="store_true",
                        help="сервер без Node.js: интерфейс приезжает собранным (scripts/pack.py)")  # fmt: skip
    args = parser.parse_args(argv)
    steps = Steps()
    env = hw.base_env()
    print(f"== Установка: {ROOT} ==")

    # 1. Python
    if sys.version_info[:2] < MIN_PYTHON:
        steps.fail("Python", f"нужен 3.12 или новее, а запущен {sys.version.split()[0]}. Установите с python.org")
        print("SETUP=FAIL")
        return 1
    steps.ok("Python", sys.version.split()[0])

    # 2. Node.js и npm
    node = () if args.no_node else node_version()
    npm = None if args.no_node else shutil.which("npm")
    if args.no_node:
        steps.skip("Node.js", "не нужен: интерфейс уже собран (--no-node)")
    elif not node or npm is None:
        steps.fail("Node.js", "не найден. Установите Node.js LTS с nodejs.org и откройте окно заново")
    elif node[0] < MIN_NODE:
        steps.fail("Node.js", f"нужен {MIN_NODE} или новее, а стоит {'.'.join(map(str, node))}")
    else:
        steps.ok("Node.js", ".".join(map(str, node)))

    # 3. .venv и пакеты Python
    venv = hw.venv_python()
    requirements = ROOT / "requirements.txt"
    if args.check:
        steps.ok(".venv", "есть") if venv else steps.skip(".venv", "нет — установка создаст")
    else:
        if venv is None:
            res = hw.run_capture([sys.executable, "-m", "venv", str(ROOT / ".venv")], env=env, timeout=300)
            if res.code != 0:
                steps.fail(".venv", "не создаётся", res.output)
            venv = hw.venv_python()
        if venv is not None and requirements.is_file():
            print("Ставлю пакеты Python (несколько минут)…", flush=True)
            pip = [str(venv), "-m", "pip", "install", "--no-input", "--disable-pip-version-check", "-r"]
            res = hw.run_capture([*pip, str(requirements)], env=env, timeout=1800)
            if res.code == 0:
                steps.ok("пакеты Python", "requirements.txt")
            else:
                steps.fail("пакеты Python", "pip не смог поставить пакеты — нужен интернет", res.output)

    # 4. Пакеты интерфейса
    for d in () if args.no_node else WEB_DIRS:
        base = ROOT / d
        if not (base / "package.json").is_file():
            continue
        if args.check:
            have = (base / "node_modules").is_dir()
            steps.ok(f"пакеты {d}", "есть") if have else steps.skip(f"пакеты {d}", "нет — установка поставит")
            continue
        if npm is None:
            steps.fail(f"пакеты {d}", "нет npm")
            continue
        print(f"Ставлю пакеты интерфейса в {d}…", flush=True)
        how = ["ci"] if (base / "package-lock.json").is_file() else ["install"]
        res = hw.run_capture([npm, *how, "--no-audit", "--no-fund"], cwd=base, env=env, timeout=1800)
        if res.code == 0:
            steps.ok(f"пакеты {d}", f"npm {how[0]}")
        else:
            steps.fail(f"пакеты {d}", f"npm {how[0]} не прошёл", res.output)

    # 5. Файл настроек. Сам .env не открываем и не печатаем: в нём ключ человека.
    env_file, sample = ROOT / ".env", ROOT / ".env.sample"
    if env_file.exists():
        steps.ok(".env", "уже есть, не трогаю")
    elif args.check:
        steps.skip(".env", "нет — установка создаст копией .env.sample")
    elif sample.is_file():
        shutil.copyfile(sample, env_file)
        steps.ok(".env", "создан копией .env.sample; ключ модели впишите сами (без ключа работает заглушка)")
    else:
        steps.fail(".env", "нет ни .env, ни .env.sample")

    # 6. Сборка интерфейса
    web = ROOT / "apps" / "web"
    if args.no_node:
        if (web / "dist" / "index.html").is_file():
            steps.ok("сборка интерфейса", "приехала готовой: apps/web/dist")
        else:
            steps.fail("сборка интерфейса", "нет apps/web/dist — соберите архив на ноутбуке: py scripts/pack.py")
    elif args.check or args.no_build:
        built = (web / "dist" / "index.html").is_file()
        steps.ok("сборка интерфейса", "есть") if built else steps.skip("сборка интерфейса", "нет — соберётся")
    elif (web / "node_modules").is_dir() and npm is not None:
        print("Собираю интерфейс…", flush=True)
        res = hw.run_capture([npm, "run", "build"], cwd=web, env=env, timeout=900)
        if res.code == 0:
            steps.ok("сборка интерфейса", "apps/web/dist")
        else:
            steps.fail("сборка интерфейса", "npm run build не прошёл", res.output)

    print()
    if steps.failed:
        print("Есть ошибки — исправьте то, что написано выше, и запустите установку ещё раз.")
        print("SETUP=FAIL")
        return 1
    if not args.check:
        print("Готово. Запуск — двойной клик по start.bat в папке проекта.")
    print("SETUP=OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

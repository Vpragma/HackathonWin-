"""Сброс демо-данных к исходным одной командой.

    py scripts/reset_demo.py                # данные человека (data/demo)
    py scripts/reset_demo.py --role tester  # данные роли (data/tester)
    py scripts/reset_demo.py --list         # кто что умеет сбрасывать

Как сервис подключается к сбросу (предложение work/proposals/run-and-ports.md, раздел 5):
- если сервис запущен — скрипт вызывает у него POST /admin/reset;
- если не запущен — модуль apps/<сервис>/reset.py с функцией reset(data_dir: Path) -> str,
  где data_dir = <данные запуска>/<сервис>.
Сервисы без reset.py пропускаются с пометкой. Последняя строка — RESET=OK или RESET=FAIL.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hwcommon as hw  # noqa: E402

ROOT = hw.ROOT

# Запускается отдельным процессом в .venv: так сброс видит зависимости сервиса и не тянет их в этот скрипт.
DRIVER = r"""
import importlib, sys
from pathlib import Path
module, app_dir, data_dir = sys.argv[1], sys.argv[2], Path(sys.argv[3])
if app_dir:
    sys.path.insert(0, app_dir)
mod = importlib.import_module(module)
fn = getattr(mod, "reset", None)
if fn is None:
    raise SystemExit("в модуле нет функции reset(data_dir)")
data_dir.mkdir(parents=True, exist_ok=True)
print(fn(data_dir) or "готово")
"""


def app_dirs() -> list[tuple[str, str, Path]]:
    """(имя, как назвать, каталог) — сервисы из таблицы плюс любые другие apps/*, где есть reset.py."""
    seen: set[Path] = set()
    out: list[tuple[str, str, Path]] = []
    for svc in hw.SERVICES:
        path = ROOT / svc.app_dir
        if not path.is_dir():
            alt = ROOT / svc.app_dir.replace("-", "_")
            path = alt if alt.is_dir() else path
        out.append((svc.name, svc.title, path))
        seen.add(path)
    apps = ROOT / "apps"
    if apps.is_dir():
        for child in sorted(apps.iterdir()):
            if child.is_dir() and child not in seen and (child / "reset.py").is_file():
                out.append((child.name, child.name, child))
    return out


def reset_over_http(url: str) -> tuple[bool, str] | None:
    """POST /admin/reset у запущенного сервиса. None — сервис не запущен или такой точки нет."""
    req = urllib.request.Request(url + "/admin/reset", data=b"{}", method="POST")  # noqa: S310 — свой адрес
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 — свой локальный адрес
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 405):
            return None
        return False, f"сервис ответил {exc.code}"
    except (urllib.error.URLError, OSError):
        return None
    try:
        detail = json.loads(body)
        text = detail.get("detail") or detail.get("message") or detail.get("status") or "готово"
    except (ValueError, AttributeError):
        text = body.strip()[:200] or "готово"
    return True, f"через работающий сервис: {text}"


def main(argv: list[str] | None = None) -> int:
    hw.setup_console()
    parser = argparse.ArgumentParser(description="Сброс демо-данных к исходным")
    parser.add_argument("--role", help="данные роли вместо данных человека")
    parser.add_argument("--list", action="store_true", help="показать, кто что умеет сбрасывать")
    args = parser.parse_args(argv)
    try:
        profile = hw.current_profile(args.role)
    except ValueError as exc:
        print(exc)
        print("RESET=FAIL")
        return 2

    python, has_venv = hw.tools_python()
    print(f"== Сброс данных: {hw.rel(profile.data_dir)} ==")
    env = hw.base_env(
        {
            "HW_PORT_BASE": str(profile.port_base),
            "HW_PROFILE": profile.name,
            "HW_DATA_DIR": str(profile.data_dir),
        }
    )
    urls = {svc.name: profile.url(svc) for svc in hw.SERVICES}
    done = failed = 0
    for name, title, path in app_dirs():
        reset_py = path / "reset.py"
        if not reset_py.is_file():
            print(f"  пропуск: {title} — нечего сбрасывать (нет {hw.rel(path)}/reset.py)")
            continue
        if args.list:
            print(f"  умеет: {title} — {hw.rel(reset_py)}")
            continue
        if name in urls and hw.port_busy(profile.port_base + next(s.offset for s in hw.SERVICES if s.name == name)):
            over_http = reset_over_http(urls[name])
            if over_http is not None:
                ok, text = over_http
                print(f"  {'сброшено' if ok else 'ошибка'}: {title} — {text}")
                done, failed = done + ok, failed + (not ok)
                continue
            print(f"  ошибка: {title} запущен, но не умеет POST /admin/reset — остановите проект и повторите")
            failed += 1
            continue
        if not has_venv:
            print(f"  ошибка: {title} — нет .venv, сброс запустить нечем")
            failed += 1
            continue
        if (path / "__init__.py").is_file() and path.name.isidentifier():
            module, app_dir = f"apps.{path.name}.reset", ""
        else:
            module, app_dir = "reset", str(path)
        data_dir = profile.data_dir / name
        res = hw.run_capture([python, "-c", DRIVER, module, app_dir, str(data_dir)], env=env, timeout=300)
        if res.code == 0:
            last = res.output.strip().splitlines()[-1] if res.output.strip() else "готово"
            print(f"  сброшено: {title} — {last}")
            done += 1
        else:
            print(f"  ошибка: {title} (код {res.code})")
            for line in hw.tail(res.output, 20).splitlines():
                print(f"      {line}")
            failed += 1

    if args.list:
        print("RESET=OK")
        return 0
    if done == 0 and failed == 0:
        print("Сбрасывать пока нечего: сброс появится вместе с имитацией банка (BACKLOG 1.4).")
    print("RESET=OK" if failed == 0 else "RESET=FAIL")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

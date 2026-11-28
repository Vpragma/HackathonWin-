"""Сброс демо-данных к исходным одной командой.

    py scripts/reset_demo.py                # данные человека (data/demo)
    py scripts/reset_demo.py --role tester  # данные роли (data/tester)
    py scripts/reset_demo.py --list         # кто что умеет сбрасывать

Как сервис подключается к сбросу:
- если сервис запущен — скрипт вызывает у него POST /_service/reset (apps/common/CONTRACTS.md, раздел 4)
  с заголовком X-Service-Key из HW_BANK_SERVICE_KEY (нет — учебное значение банка по умолчанию);
- если не запущен — модуль reset.py сервиса (apps/<сервис>/reset.py или пакет внутри каталога,
  например apps/mockbank-b/mockbank_b/reset.py) с функцией reset(data_dir: Path) -> str,
  где data_dir = <данные запуска>/<сервис>.
Сервисы без сброса пропускаются с пометкой. Последняя строка — RESET=OK или RESET=FAIL.
"""

from __future__ import annotations

import argparse
import json
import os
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


# Служебный ключ банка для /_service/* (заголовок X-Service-Key; Р-34, apps/common/settings.py).
# Учебное значение по умолчанию совпадает с настройками банка: это ключ имитации, а не секрет.
SERVICE_KEY_VARS = ("HW_BANK_SERVICE_KEY",)
SERVICE_KEY_DEFAULT = "hw-dev-service-key"
SERVICE_KEY_HEADER = "X-Service-Key"


def app_dirs() -> list[tuple[str, str, Path | None, int | None]]:
    """(имя, как назвать, каталог или None, смещение порта или None) — сервисы из таблицы и другие apps/* с reset.py."""
    out: list[tuple[str, str, Path | None, int | None]] = []
    seen: set[Path] = set()
    for svc in hw.SERVICES:
        path = hw.resolve_app_dir(svc.app_dir)
        out.append((svc.name, svc.title, path, svc.offset))
        if path is not None:
            seen.add(path)
    apps = ROOT / "apps"
    if apps.is_dir():
        for child in sorted(apps.iterdir()):
            if child.is_dir() and child not in seen and hw.module_candidates(child, ("reset.py",)):
                out.append((child.name, child.name, child, None))
    return out


def service_key() -> str:
    for var in SERVICE_KEY_VARS:
        value = os.environ.get(var, "").strip()
        if value:
            return value
    return SERVICE_KEY_DEFAULT


def reset_over_http(url: str) -> tuple[bool | None, str]:
    """POST /_service/reset у запущенного сервиса. (True|False, текст) или (None, почему не вышло)."""
    req = urllib.request.Request(url + "/_service/reset", data=b"{}", method="POST")  # noqa: S310 — свой адрес
    req.add_header("Content-Type", "application/json")
    req.add_header(SERVICE_KEY_HEADER, service_key())
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 — свой локальный адрес
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 405):
            return None, "у сервиса нет POST /_service/reset"
        if exc.code in (401, 403):
            names = " или ".join(SERVICE_KEY_VARS)
            hint = f"задайте тот же {names}, что в .env, в окружении этой команды"
            return False, f"сервис не принял служебный ключ (код {exc.code}); {hint}"
        return False, f"сервис ответил {exc.code}"
    except (urllib.error.URLError, OSError) as exc:
        return None, f"сервис не ответил: {exc}"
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
    done = failed = 0
    for name, title, path, offset in app_dirs():
        if path is None:
            print(f"  пропуск: {title} — ещё не написан")
            continue
        modules = hw.module_candidates(path, ("reset.py",))
        running = offset is not None and hw.port_busy(profile.port_base + offset)
        if args.list:
            how = [hw.rel(m[2]) for m in modules[:1]] + (
                ["POST /_service/reset, если запущен"] if offset is not None else []
            )
            print(f"  {title}: {'; '.join(how) or 'нечего сбрасывать'}")
            continue
        if running:
            ok, text = reset_over_http(f"http://127.0.0.1:{profile.port_base + offset}")
            if ok is None:
                print(f"  ошибка: {title} запущен, но сбросить его не вышло: {text}. Остановите проект и повторите.")
                failed += 1
            else:
                print(f"  {'сброшено' if ok else 'ошибка'}: {title} — {text}")
                done, failed = done + int(ok), failed + int(not ok)
            continue
        if not modules:
            print(f"  пропуск: {title} — нечего сбрасывать (нет reset.py)")
            continue
        if not has_venv:
            print(f"  ошибка: {title} — нет .venv, сброс запустить нечем")
            failed += 1
            continue
        module, sys_dir, _ = modules[0]
        data_dir = profile.data_dir / name
        res = hw.run_capture([python, "-c", DRIVER, module, sys_dir, str(data_dir)], env=env, timeout=300)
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
